"""Ouroboros, a landing queue for one computer: hand in a finished branch and go on. The queue brings it onto main.

    python ouroboros.py hand-in [branch] [--wait]   as it is committed now. Without a name: the branch checked out here.
                                                    --title "What it brings, in one plain sentence"
    python ouroboros.py status [--json]             what lands, what waits, how the last ones ended, and who builds
    python ouroboros.py status --watch              the same, kept open and always up to date, until Ctrl+C
    python ouroboros.py take-out [branch]           out of the queue again
    python ouroboros.py wait [branch]               until it has ended: 0 if it landed, 1 if not, and it says why
    python ouroboros.py follow                      after a landing: put the branch checked out here onto the new main
    python ouroboros.py not-uploaded                what is on main and not uploaded
    python ouroboros.py start                       go on after the queue was stopped. hand-in and wait do it too
    python ouroboros.py build [--small] [-- ...]    build this checkout when it is its turn, or run the command after --
    python ouroboros.py turn <name> -- ...          run a heavy program when it is its turn, such as a game: [turns.<name>] in the settings
    python ouroboros.py limit --for <process id>    keep a program, and all that it starts from now on, to the [limit] of the settings
    python ouroboros.py init                        write the settings file ouroboros.toml, to be filled in
    python ouroboros.py settings [file]             whether ouroboros.toml is right, and what it says. Or another file, before it is in its place

One program at a time works through the queue, in worktrees of its own. hand-in starts it, and it ends when nothing waits. It rebases
a copy of the branch onto the newest main, renews the generated files, builds, runs every check, and moves main forward to exactly
what it has checked. If something is wrong, only that branch is out. It uploads nothing. If it is killed, it goes on where main is.
What is special in a project stands in its file ouroboros.toml. The project Ouroboros explains all settings in docs/settings.md, and the
files of the queue in docs/files.md.

This one file is the whole program. It needs Python 3.12 and git 2.40, and nothing else."""
import sys

if __name__ == "__main__" and not sys.flags.safe_path:
    del sys.path[0]     # the folder of this file: a script of the project beside it, such as numbers.py, would be taken for a part of Python

import argparse
import concurrent.futures
import contextlib
import ctypes
import errno
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import textwrap
import threading
import time
import traceback
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

if sys.version_info < (3, 12):
    sys.exit("Ouroboros needs Python 3.12 or newer.")
import tomllib

VERSION = "0.4.0"
MINUTE = 60
AGAIN = 5 * MINUTE      # until a branch is tried again that could not land through no fault of its own
WINDOWS = os.name == "nt"
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}


class Out(Exception):
    """The branch cannot land as it is: at which step, why in a few words, and all there is to say."""

    def __init__(self, step, reason, text):
        super().__init__(text)
        self.step, self.reason = step, reason


class Later(Exception):
    """Not the fault of the branch: it stays in the queue and is tried again."""


class Wrong(Exception):
    """The settings file cannot be used as it is."""


# ---------------------------------------------------------------- Settings

FILE = "ouroboros.toml"
START_OF_SETTINGS = '''# Settings of Ouroboros, the landing queue. All of them: docs/settings.md of Ouroboros.
main = "{main}"

# Commands run in the root of the project. They are right if they end with 0.
# build = "make"
# test = "make test"

# Whoever changes only this needs no build and no tests.
# no_build = ["docs/", "README.md"]
'''


def a_text(value, where):
    if not isinstance(value, str) or not value:
        raise Wrong(f"{where} has to be a text.")
    return value


def yes_or_no(value, where):
    if not isinstance(value, bool):
        raise Wrong(f"{where} has to be true or false.")
    return value


def a_number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise Wrong(f"{where} has to be a number.")
    return value


def a_count(value, where):
    if not isinstance(value, int) or a_number(value, where) < 1:
        raise Wrong(f"{where} has to be a whole number from 1 on.")
    return value


def some_texts(value, where):
    if not isinstance(value, list):
        raise Wrong(f"{where} has to be a list of texts.")
    return [a_text(each, where) for each in value]


def a_command(value, where):
    """A text goes to the shell of the system. A list is a program and its arguments, without a shell."""
    return a_text(value, where) if isinstance(value, str) else some_texts(value, where) or a_text("", where)


def a_pattern(value, where):
    try:
        return re.compile(a_text(value, where), re.MULTILINE)
    except re.error as problem:
        raise Wrong(f"{where} is no regular expression: {problem}") from None


def table_of(kind):
    def read(value, where):
        if not isinstance(value, dict):
            raise Wrong(f"{where} has to be a table.")
        return {name: kind(each, f"{where}.{name}") for name, each in value.items()}
    return read


def a_table(value, where, **known):
    """The values of one table. known says for each name of which kind it is and what it is if it is missing; ... is one that has to be there."""
    if not isinstance(value, dict):
        raise Wrong(f"{where} has to be a table.")
    front = f"{where}." if where else ""
    if strange := [name for name in value if name not in known]:
        elsewhere = "" if where or strange[0] not in ("run", "minutes", "show", "later", "inputs", "files", "name", "log") else " It belongs into a table, such as [build] or [[test]]."
        raise Wrong(f"{front}{strange[0]} is no setting.{elsewhere} There are: {', '.join(known)}.")
    if missing := [name for name, (_, usual) in known.items() if usual is ... and name not in value]:
        raise Wrong(f"{front}{missing[0]} is missing.")
    return SimpleNamespace(**{name: kind(value[name], front + name) if name in value else usual for name, (kind, usual) in known.items()})


def a_build(value, where):
    return a_table({"run": value} if isinstance(value, (str, list)) else value, where,
                   run=(a_command, ...), inputs=(some_texts, []), minutes=(a_number, 60), show=(a_pattern, None), later=(a_pattern, None))


def a_test(value, where):
    one = a_table({"run": value, "name": value} if isinstance(value, str) else value, where,
                  name=(a_text, "tests"), run=(a_command, ...), fault=(a_text, None), minutes=(a_number, 15), show=(a_pattern, None),
                  early=(yes_or_no, False), beside=(yes_or_no, False), always=(yes_or_no, False),
                  log=(a_text, None), done=(a_pattern, None), all=(a_pattern, None), failed=(a_pattern, None), listed=(a_pattern, None), ran=(a_pattern, None),
                  groups=(table_of(some_texts), {}), alone=(some_texts, []), join=(a_text, " "), side_by_side=(a_count, None), memory=(a_number, 0))
    if bool(one.listed) != bool(one.ran):
        raise Wrong(f"{where}: listed and ran belong together.")
    if one.groups and "{tests}" not in str(one.run):
        raise Wrong(f"{where}.run has to say with {{tests}} where the tests of a group go.")
    for name in ("all", "failed", "listed", "ran"):
        if (each := getattr(one, name)) and each.groups != 1:
            raise Wrong(f"{where}.{name} needs one pair of round brackets, around what is to be read.")
    return one


def generated_files(value, where):
    return a_table(value, where, files=(some_texts, ...), run=(a_command, ...), after_build=(yes_or_no, False), inputs=(some_texts, []), minutes=(a_number, 15))


def room(free_gb, load, seconds):
    usual = {"free_gb": free_gb, "load": load, "seconds": seconds}
    return lambda value, where: a_table(value, where, **{name: (a_number, each) for name, each in usual.items()})


def rules_for_builds(value, where):
    big, small = room(16, 80, 20), room(8, 90, 5)
    return a_table(value, where, folder=(a_text, "ouroboros/builds"), always=(a_count, 2), at_most=(a_count, 4), gap=(a_number, 1), needs_gb=(a_number, 0),
                   big=(big, big({}, "")), small=(small, small({}, "")))


def rules_for_a_turn(value, where):
    rule = a_table(value, where, at_most=(a_count, 1), minutes=(a_number, 30), patience=(a_number, 10), seconds=(a_number, 20), free_gb=(a_number, 4),
                   load=(a_number, 90), card_gb=(a_number, 0), card_load=(a_number, 75), title=(a_text, None), about=(a_text, None),
                   big_gb=(a_number, None), at_most_big=(a_count, None), pass_big=(a_number, None),
                   disturbs=(some_texts, []), give_up=(a_number, 5))
    rule.disturbs = [a_pattern(each, f"{where}.disturbs") for each in rule.disturbs]
    for name in ("at_most_big", "pass_big"):
        if getattr(rule, name) is not None and rule.big_gb is None:
            raise Wrong(f"{where}.{name} needs big_gb, which says from how many GB on a program is big.")
    rule.at_most_big, rule.pass_big = rule.at_most_big or 1, 5 if rule.pass_big is None else rule.pass_big
    return rule


def what_goes_first(value, where):
    return a_table(value, where, files=(some_texts, []), why=(a_text, "it changes what the settings let go first"))


def a_limit(value, where):
    return a_table(value, where, processor=(a_number, 100), card_memory=(a_number, 90), free_gb=(a_number, 0), patience=(a_number, 10))


def many(kind):
    def read(value, where):
        return [kind(each, f"{where}[{place}]" if isinstance(value, list) else where) for place, each in enumerate(value if isinstance(value, list) else [value], 1)]
    return read


def understand(content, where=FILE):
    """The settings that a text says, with the usual value for what it does not say."""
    try:
        value = tomllib.loads(content)
    except tomllib.TOMLDecodeError as problem:
        raise Wrong(f"{where} cannot be read: {problem}") from None
    try:
        found = a_table(value, "", main=(a_text, None), build=(a_build, None), test=(many(a_test), []), generated=(many(generated_files), []), no_build=(some_texts, []),
                        no_title=(some_texts, ["docs/", "doc/", "tests/", "test/", "README*", "CHANGELOG*"]), slow_while=(some_texts, []), at_once=(a_count, 4),
                        environment=(table_of(a_text), {}), builds=(rules_for_builds, rules_for_builds({}, "builds")),
                        limit=(a_limit, a_limit({}, "limit")), first=(what_goes_first, what_goes_first({}, "first")), turns=(table_of(rules_for_a_turn), {}))
        if strange := [name for name in found.turns if not re.fullmatch(r"\w+", name)]:
            raise Wrong(f"turns.{strange[0]}: the name of a turn is one word.")
        names_ = [one.name for one in found.test]
        if len(set(names_)) < len(names_):
            raise Wrong("Two tests have the same name.")
    except Wrong as problem:
        raise Wrong(f"{where}: {problem}") from None
    found.said = set(value)
    found.written = [name for one in found.generated for name in one.files]
    return found


def settings_of(commit):
    """Those of a commit, or None if it has none."""
    there = try_git("show", f"{commit}:{FILE}", at=COMMON)
    return understand(there.stdout, f"{FILE} of {commit.removeprefix('refs/heads/')[:40]}") if there.returncode == 0 else None


def settings_of_main():
    """What is wrong on main must not keep out the branch that puts it right, so the usual values count then."""
    if "settings" in KEPT:
        return KEPT["settings"]
    with contextlib.suppress(Wrong):
        return settings_of(REF) or understand("")
    return understand("")


KEPT = {}       # the settings of main, in the live view: it reads them anew only when main has moved


def settings_here():
    """Those of the files of this checkout, else those of main. The limit and the turns are those of main as soon as it has some: they are for
    all who work on this computer, so nobody goes on with older ones."""
    file, main = checkout_here() / FILE, settings_of_main()
    found = understand(file.read_text("utf-8-sig")) if file.exists() else main
    for name in {"limit", "turns"} & main.said:
        setattr(found, name, getattr(main, name))
    found.first = main.first        # also if main names nothing: no branch lets itself go first
    return found


def fits(patterns):
    """A function that says whether a path is one of these. A folder ends with /, * is anything but /, and ** anything."""
    parts = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    ready = [re.compile("".join(parts.get(part) or re.escape(part) for part in re.split(r"(\*\*/|\*\*|\*|\?)", each)) + (".*" if each.endswith("/") else ""), re.DOTALL)
             for each in patterns]
    return lambda name: any(each.fullmatch(name) for each in ready)


def goes_first(settings, changed):
    """Whether work that changes these files stands before all other work that waits, in every line. It has to be that work alone: whatever else it
    changes may only be what does not say what a branch brings, such as docs and tests."""
    if not settings.first.files:
        return False
    named, beside = fits(settings.first.files), fits([*settings.no_title, *settings.no_build, *settings.written])
    return any(map(named, changed)) and all(named(each) or beside(each) for each in changed)


# ---------------------------------------------------------------- Programs that the computer does not let run

# How a program ends that the system did not let start, or ended from outside, as at a shutdown. None of it says anything about a branch.
FROM_OUTSIDE = {
    0xC0000142: "it could not start, as when the computer shuts down or has no room for more programs",        # STATUS_DLL_INIT_FAILED
    0xC000026B: "it could not start, as the computer shuts down",       # STATUS_DLL_INIT_FAILED_LOGOFF
    0xC0000017: "there was no memory to start it",      # STATUS_NO_MEMORY
    0xC000012D: "there was no memory to start it",      # STATUS_COMMITMENT_LIMIT
    0xC000013A: "it was ended from outside",            # STATUS_CONTROL_C_EXIT
    0x40010004: "it was ended from outside, as at a shutdown",          # DBG_TERMINATE_PROCESS
} if WINDOWS else {-each: "it was ended from outside, as at a shutdown" for each in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}


def ended_from_outside(code):
    """Why the exit code of a program says nothing about what it checked, or None."""
    return f"{FROM_OUTSIDE[code]} (exit code {f'0x{code:08X}' if WINDOWS else code})" if code in FROM_OUTSIDE else None


def is_own_fault(problem):
    """Whether a program cannot be started because of what was asked for, and not for want of room: it is not there, or is no program."""
    return isinstance(problem, (FileNotFoundError, NotADirectoryError, PermissionError)) or getattr(problem, "winerror", None) == 193 or problem.errno == errno.ENOEXEC


def goes_down():
    """Whether the computer shuts down or starts no programs any more, in a few words, or None. A script whose own programs were ended says only that
    it failed, so whoever finds a fault asks this before believing it."""
    if WINDOWS and ctypes.windll.user32.GetSystemMetrics(0x2000):       # SM_SHUTTINGDOWN
        return "The computer is shutting down."
    try:
        try_git("--version")
    except Later as problem:
        return str(problem)
    return None


# ---------------------------------------------------------------- Git


def clean_environment():
    # A hook runs with variables that name the index and folder of the git command that called it.
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def try_git(*arguments, at=None):
    """Later if git itself could not run: then its answer says nothing, neither yes nor no."""
    try:
        answer = subprocess.run(["git", *map(str, arguments)], cwd=at, env={**clean_environment(), "GIT_EDITOR": "true", "GIT_ASK_YESNO": "false"},
                                stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", **QUIET)
    except OSError as problem:
        if is_own_fault(problem):
            raise
        raise Later(f"git cannot be started now: {problem}") from None
    if why := ended_from_outside(answer.returncode):
        raise Later(f"git could not run: {why}")
    return answer


def git(*arguments, at=None):
    return raw_git(*arguments, at=at).strip()


def raw_git(*arguments, at=None):
    answer = try_git(*arguments, at=at)
    if answer.returncode:
        raise RuntimeError(f"git {' '.join(map(str, arguments))[:200]}: {(answer.stderr or answer.stdout).strip()}")
    return answer.stdout


def is_in(commit, other):
    return try_git("merge-base", "--is-ancestor", commit, other, at=COMMON).returncode == 0


def names(*arguments, at=None):
    return [name for name in raw_git(*arguments, "-z", at=at).split("\0") if name]


def checkout_goes_first(settings, top):
    """Whether the work in a worktree does, with what is not committed yet."""
    if not settings.first.files or same(str(top), str(MAIN)):
        return False
    try:
        base = git("merge-base", "HEAD", REF, at=top)
        return goes_first(settings, [*names("diff", "--name-only", base, at=top), *names("ls-files", "--others", "--exclude-standard", at=top)])
    except RuntimeError:        # this folder belongs to another project
        return False


def one_line(commit):
    return git("log", "-1", "--format=%h %s", commit, at=COMMON)


def find_places(anywhere=False):
    """With anywhere: outside of every project it is the one that this program lies in."""
    global COMMON, MAIN, HOME, CACHE, PLACE, WORK, SKETCH, BRANCH, REF, PROGRAM, CALL
    found = try_git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if found.returncode and anywhere:
        found = try_git("rev-parse", "--path-format=absolute", "--git-common-dir", at=Path(__file__).resolve().parent)
    if found.returncode:
        sys.exit("This is no folder of a git project.")
    COMMON = Path(found.stdout.strip()).resolve()
    if COMMON.name != ".git":
        sys.exit("Ouroboros needs a project with a main checkout, whose git folder is .git in it.")
    MAIN = COMMON.parent
    HOME = COMMON / "ouroboros"
    CACHE = Path(os.environ.get("LOCALAPPDATA") if WINDOWS else os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    PLACE = CACHE / "ouroboros"
    # Not inside the main checkout: what runs there would stand in the way of whoever works there.
    mark = hashlib.sha1(str(COMMON).lower().encode()).hexdigest()[:8]
    WORK = PLACE / f"{MAIN.name}-{mark}"
    SKETCH = WORK.with_name(WORK.name + "-rebase")
    BRANCH = main_branch()
    REF = f"refs/heads/{BRANCH}"
    PROGRAM, CALL = program_of_main()
    for name in ("waiting", "logs"):
        (HOME / name).mkdir(parents=True, exist_ok=True)


def checkout_here():
    found = try_git("rev-parse", "--show-toplevel")
    return MAIN if found.returncode else Path(found.stdout.strip())


def main_branch():
    for folder in (checkout_here(), MAIN):
        with contextlib.suppress(OSError, ValueError):
            named = tomllib.loads((folder / FILE).read_text("utf-8-sig")).get("main")
            if named and isinstance(named, str):
                return named
    return next((name for name in ("main", "master") if try_git("rev-parse", "-q", "--verify", f"refs/heads/{name}", at=COMMON).returncode == 0),
                try_git("symbolic-ref", "-q", "--short", "HEAD", at=MAIN).stdout.strip() or "main")


def program_of_main():
    """Which program works through the queue, and how to call it. If the project has a copy of it: always the one of the main checkout."""
    own = Path(__file__).resolve()
    found = try_git("rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel", at=own.parent).stdout.splitlines()
    if len(found) == 2 and Path(found[0]).resolve() == COMMON:
        name = own.relative_to(Path(found[1]).resolve()).as_posix()
        return MAIN / name if (MAIN / name).exists() else own, call(name)
    return own, call(own)


def call(program):
    return f"{'python' if WINDOWS else 'python3'} " + (f'"{program}"' if " " in str(program) else str(program))


# ---------------------------------------------------------------- Files of the queue


class Lock:
    """Held by one program at a time. The system lets go of it if the program is killed."""

    def __init__(self, name):
        self.path = HOME / name

    def take(self):
        self.file = open(self.path, "a+")
        try:
            if WINDOWS:
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.file.close()
            return False

    def release(self):
        self.file.close()

    def __enter__(self):
        while not self.take():
            time.sleep(0.05)

    def __exit__(self, *_):
        self.release()


def patiently(action):
    """Windows refuses for a moment while another program reads the file."""
    for _ in range(100):
        with contextlib.suppress(PermissionError):
            return action()
        time.sleep(0.05)
    return action()


def write_json(file, value):
    new = file.with_name(f"{file.name}.{os.getpid()}-{threading.get_ident()}.new")
    new.write_text(json.dumps(value, indent=1), "utf-8")
    patiently(lambda: os.replace(new, file))


def read_json(file):
    try:
        return json.loads(patiently(lambda: file.read_text("utf-8")))
    except (FileNotFoundError, ValueError):
        return None


def waiting_file(branch):
    return HOME / "waiting" / f"{quote(branch, safe='')}.json"


def waiting():
    """The branches that wait or are at work, in their order."""
    found = [entry for file in (HOME / "waiting").glob("*.json") if (entry := read_json(file))]
    settings = settings_of_main() if found else None
    return sorted(found, key=lambda entry: (not branch_goes_first(settings, entry["commit"]), entry["at"]))


CHANGED = {}        # by commit


def branch_goes_first(settings, commit):
    if not settings.first.files:
        return False
    if commit not in CHANGED:
        try:
            CHANGED[commit] = names("diff", "--name-only", f"{REF}...{commit}", at=COMMON)
        except RuntimeError:        # it shares nothing with main, which its landing will say
            CHANGED[commit] = []
    return goes_first(settings, CHANGED[commit])


def still_waits(entry):
    now = read_json(waiting_file(entry["branch"]))
    return bool(now) and now["commit"] == entry["commit"]


def finish(entry, state, text, step=None, reason=None, **more):
    """Writes how it ended, then takes the branch out, unless it was handed in anew meanwhile."""
    began = NOW.get("began") or time.time()
    result = {"branch": entry["branch"], "title": entry["title"], "worker": entry["worker"], "commit": entry["commit"], "state": state, "step": step,
              "reason": reason, "text": text, "ended": time.time(), "seconds": round(time.time() - began), **more}
    with open(HOME / "history.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(result) + "\n")
    if still_waits(entry):
        patiently(lambda: waiting_file(entry["branch"]).unlink(missing_ok=True))
    say(f"{entry['branch']}: {state}" + (f" as {more['tip'][:10]}" if more.get("tip") else f". {reason or text.splitlines()[0]}"))
    write_status()


def hold(entry, why):
    with Lock("state"):
        if still_waits(entry):
            write_json(waiting_file(entry["branch"]), {**entry, "held": why, "again": time.time() + AGAIN})
    say(f"{entry['branch']} waits: {why}")


def history():
    """How every branch ended, the newest first. A line that a crash cut off does not count."""
    found = []
    with contextlib.suppress(FileNotFoundError):
        for line in (HOME / "history.jsonl").read_text("utf-8").splitlines():
            with contextlib.suppress(ValueError):
                found.append(json.loads(line))
    return found[::-1]


def landed_before():
    """What has landed, the newest first: which commit was handed in, and what became of it on main."""
    return [old for old in history() if old["state"] == "landed" and old.get("tip")]


def say(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"
    with open(HOME / "runner.log", "a", encoding="utf-8") as file:
        file.write(line + "\n")


@contextlib.contextmanager
def timed(what):
    start = time.monotonic()
    try:
        yield
    finally:
        say(f"  {time.monotonic() - start:6.1f} s  {what}")


# ---------------------------------------------------------------- What everybody can see

STEPS = ["rebase", "build", "tests", "land"]
ALIVE = 20              # seconds without a sign of life after which the queue counts as stopped
SHOWN = threading.RLock()
NOW = {}                # what this program does, if it is the one that works through the queue


def step(name):
    """The queue begins with a step. Going back to the first one is a new landing."""
    with SHOWN:
        if name == STEPS[0] or not NOW.get("steps"):
            NOW["steps"], NOW["began"] = [], time.time()
        if NOW["steps"]:
            NOW["steps"][-1]["ended"] = time.time()
        NOW["steps"].append({"name": name, "began": time.time(), "ended": None})
        NOW.pop("tests", None)
        write_status()


def at_work(entries):
    with SHOWN:
        NOW["branches"] = [{key: entry[key] for key in ("branch", "title", "worker", "commit")} for entry in entries]
        write_status()


def at_rest():
    with SHOWN:
        for name in ("branches", "steps", "began", "tests", "short", "split"):
            NOW.pop(name, None)
        write_status()


def write_status():
    """status.json for whoever shows the queue. docs/files.md describes the fields: change both together."""
    with SHOWN:
        if NOW.get("alive"):
            write_json(HOME / "now.json", NOW)
    settings = settings_of_main()
    about = {"call": CALL, "tickets": str(ticket_folder(settings)), "main": BRANCH, "version": VERSION,
             "first": settings.first.why if settings.first.files else None,
             "turns": [{"name": name, "title": rule.title, "about": rule.about} for name, rule in settings.turns.items()]}
    status = how_it_stands(settings)
    if read_json(HOME / "about.json") != about:        # where the panel finds the rest
        write_json(HOME / "about.json", about)
    write_json(HOME / "status.json", status)


def main_and_uploads():
    left = try_git("log", "--format=%h %s", f"refs/remotes/origin/{BRANCH}..{REF}", at=COMMON)
    return {"main": git("rev-parse", "--short", REF, at=COMMON), "not_uploaded": left.stdout.splitlines() if left.returncode == 0 else None}


def how_it_stands(settings):
    """What status.json says."""
    now, ended = read_json(HOME / "now.json") or {}, history()
    queue = waiting()
    # One that has just ended is no more at work, even if the queue still tidies up behind it. Before the first step they still wait.
    at_it = [each for each in now.get("branches", ()) if now.get("steps") and any(entry["branch"] == each["branch"] and entry["commit"] == each["commit"] for entry in queue)]
    busy = {each["branch"] for each in at_it}
    took = [old["seconds"] for old in ended if old["state"] == "landed" and old.get("tip") and old["seconds"]][:10]
    return {
        "written": time.time(),
        "alive": now.get("alive"),
        "now": {"branches": at_it, "began": now["began"], "steps": now["steps"], "tests": now.get("tests"), "short": now.get("short"), "split": now.get("split")} if busy else None,
        "waiting": [{**{key: entry[key] for key in ("branch", "title", "worker", "commit")}, "since": entry["at"], "held": entry.get("held"), "again": entry.get("again"),
                     "first": settings.first.why if branch_goes_first(settings, entry["commit"]) else None}
                    for entry in queue if entry["branch"] not in busy],
        "results": [{key: old.get(key) for key in ("branch", "title", "worker", "state", "commit", "tip", "step", "reason", "log", "ended", "seconds")} for old in ended[:20]],
        "usual_seconds": round(statistics.median(took)) if took else None,
        **main_and_uploads(),
    }


def give_signs_of_life(end):
    while not end.wait(2):
        try:
            with SHOWN:
                if end.is_set():
                    return
                NOW["alive"] = time.time()
                if NOW.get("steps") and NOW["steps"][-1]["name"] == "tests":
                    NOW["tests"] = count_tests()
                write_status()
        except Exception as failure:        # it only shows something, so it must not stop anything
            say(f"  the status could not be written: {failure}")


# ---------------------------------------------------------------- The computer


def memory():
    """What is free in GB, the smaller one of what is really free and what programs can still reserve, and how much of all is reserved in percent."""
    if WINDOWS:
        status = (ctypes.c_uint64 * 8)()        # MEMORYSTATUSEX
        status[0] = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(status)
        free, total, left = status[2], status[3], status[4]
        return min(free, left) / 2 ** 30, round(100 - 100 * left / total)
    with contextlib.suppress(OSError, KeyError):
        said = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
        return said["MemAvailable"] / 2 ** 20, round(100 - 100 * said["MemAvailable"] / said["MemTotal"])
    return 0, 0         # not known: then nobody gets more than the first ones always have


def lack_of_memory(settings, mine=None):
    """Why nothing new may begin, in a few words, or None. A build needs most of its memory only in its middle, long after its start: so while one
    runs, other than that of the ticket mine, room for it is kept too."""
    least, free = settings.limit.free_gb, memory()
    if not least or not any(free):      # nobody asks for it, or this system does not say it
        return None
    building = settings.builds.needs_gb and any(each.builds and each.name != mine for each in tickets(ticket_folder(settings)))
    needed = least + (settings.builds.needs_gb if building else 0)
    if free[0] >= needed:
        return None
    return f"memory is short: {free[0]:.0f} GB are free, {needed:g} are needed for something new to begin{' beside a build' if building else ''}"


def processor():
    """How busy it is, in percent."""
    if not WINDOWS:
        return min(100, 100 * os.getloadavg()[0] / (os.cpu_count() or 1))
    before = processor_times()
    time.sleep(0.4)
    return busy_since(before)


def processor_times():
    """On Windows: how long it was idle since the start of the computer, in the system, which counts that too, and in programs."""
    times = (ctypes.c_uint64 * 3)()
    ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(times, place * 8) for place in range(3)))
    return tuple(times)


def busy_since(before):
    idle, kernel, user = (new - old for new, old in zip(processor_times(), before))
    return 100 - 100 * idle / max(1, kernel + user)


def card():
    """The graphics card: how busy it is in percent, and how many GB of its memory are in use and there are. None if nobody says it."""
    with contextlib.suppress(OSError, ValueError, IndexError, subprocess.SubprocessError):
        said = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=20, **QUIET).stdout
        busy, used, there = (float(each) for each in said.splitlines()[0].split(","))
        return busy, used / 1024, there / 1024
    return None


def leave_room(percent, process=None):
    """From here on this program, or another one that is named, and all that they start keep to so many percent of the processor. They get only some of its threads, always the
    same ones: so all who keep to it do so together, however many they are, and the others are free for whoever sits at the computer."""
    if percent >= 100:
        return
    if WINDOWS:
        # A job, not only the setting of the process: some programs give themselves all threads again, and out of a job they cannot.
        # It lasts as long as a program is in it. What a program under it starts can no longer leave the other jobs that this one is in, and
        # ends with them: whoever starts something that has to outlive it names that one instead of itself.
        windows = ctypes.WinDLL("kernel32", use_last_error=True)
        for name in ("GetCurrentProcess", "OpenProcess", "CreateJobObjectW"):
            getattr(windows, name).restype = ctypes.c_void_p
        who = ctypes.c_void_p(windows.OpenProcess(0x501, False, process) if process else windows.GetCurrentProcess())
        mine, there = ctypes.c_size_t(), ctypes.c_size_t()
        if windows.GetProcessAffinityMask(who, ctypes.byref(mine), ctypes.byref(there)) and (rest := mine.value & sum(1 << each for each in shared_threads(there.value.bit_count(), percent))):
            limits = (ctypes.c_uint64 * 8)()        # JOBOBJECT_BASIC_LIMIT_INFORMATION
            limits[2], limits[6] = 0x10, rest       # its LimitFlags: JOB_OBJECT_LIMIT_AFFINITY, and its Affinity
            job = ctypes.c_void_p(windows.CreateJobObjectW(None, None))
            windows.SetInformationJobObject(job, 2, limits, ctypes.sizeof(limits))
            windows.AssignProcessToJobObject(job, who)
    elif hasattr(os, "sched_setaffinity"):
        if rest := os.sched_getaffinity(process or 0) & shared_threads(os.cpu_count() or 1, percent):
            os.sched_setaffinity(process or 0, rest)


def shared_threads(count, percent):
    """Those that stay free are spread out, as some processors have fast and slow cores next to each other."""
    free = min(count - 1, math.ceil(count * (100 - percent) / 100 - 1e-9))
    return {each for each in range(count) if (each + 1) * free // count == each * free // count}


def shortage(busy=processor):
    """What builds lack at the moment, in a few words, or None. The same limits as in the panel."""
    free, reserved = memory()
    if not reserved:
        return None
    if free < 4 or reserved >= 80:
        return "memory is short"
    return "the processor is busy" if busy() > 95 else None


def is_wanted_elsewhere(programs):
    """Whether one of the programs runs for which the queue goes slow."""
    if not programs:
        return False
    if WINDOWS:
        running = {name.lower() for name in names_running()}
    else:
        running = {Path(line.strip()).name.lower() for line in subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True).stdout.splitlines()}
    return any(fnmatch.filter(running, each.lower()) for each in programs)


def programs_running():
    """Of each program its name, then its command line, then whether it computes on the graphics card. None if the system does not say it."""
    try:
        if WINDOWS:
            said = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process "
                                   "| ForEach-Object { \"$($_.ProcessId) $($_.Name) $($_.CommandLine -replace '\\s+', ' ')\" }"],
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=60, check=True, **QUIET).stdout
        else:
            said = subprocess.run(["ps", "-eo", "pid=,comm=,args="], capture_output=True, encoding="utf-8", errors="replace", timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    computes = set()
    with contextlib.suppress(OSError, subprocess.SubprocessError):      # no such card
        computes = set(subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"], capture_output=True, text=True, timeout=20, **QUIET).stdout.split())
    found = [line.split(None, 1) for line in said.splitlines() if len(line.split(None, 1)) == 2]
    return {int(process): line.strip() + " (on the graphics card)" * (process in computes) for process, line in found if process.isdigit()}


def disturbance(patterns):
    """What would spoil a measurement now although it has no turn, in a few words, or None."""
    if not patterns:
        return None
    running = programs_running()
    if running is None:
        return "the system does not say which programs run"
    for process, line in running.items():
        if process != os.getpid() and any(each.search(line) for each in patterns):
            return f"{line.split()[0]} (process {process}) runs without a turn"
    return None


def names_running():
    """The programs that run on Windows. Asked of it directly: tasklist takes a second of the processor, and those who wait ask again and again."""
    windows = ctypes.WinDLL("kernel32", use_last_error=True)
    windows.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    seen = ctypes.c_void_p(windows.CreateToolhelp32Snapshot(2, 0))      # TH32CS_SNAPPROCESS
    one = (ctypes.c_wchar * 284)()          # PROCESSENTRY32W, 568 bytes: its size comes first, and the name begins at byte 44
    ctypes.cast(one, ctypes.POINTER(ctypes.c_uint32))[0] = ctypes.sizeof(one)
    more = windows.Process32FirstW(seen, one)
    while more:
        yield ctypes.wstring_at(ctypes.addressof(one) + 44)
        more = windows.Process32NextW(seen, one)
    windows.CloseHandle(seen)


def is_running(process):
    if not WINDOWS:
        try:
            os.kill(process, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True
    windows = ctypes.WinDLL("kernel32", use_last_error=True)
    windows.OpenProcess.restype = ctypes.c_void_p
    handle = windows.OpenProcess(0x100000, False, process)      # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() == 5     # there, but of another user
    ended = windows.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0
    windows.CloseHandle(ctypes.c_void_p(handle))
    return not ended


class Leash:
    """What a program has started ends with it. On Windows it is a job, and holds also when the queue itself is killed."""

    def __init__(self, process):
        self.process, self.job = process, None
        if not WINDOWS:
            return
        windows = ctypes.WinDLL("kernel32", use_last_error=True)
        windows.CreateJobObjectW.restype = ctypes.c_void_p
        self.windows, self.job = windows, ctypes.c_void_p(windows.CreateJobObjectW(None, None))
        limits = (ctypes.c_uint64 * 18)()       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        limits[2] = 0x2000                      # its LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        windows.SetInformationJobObject(self.job, 9, limits, ctypes.sizeof(limits))
        windows.AssignProcessToJobObject(self.job, ctypes.c_void_p(int(process._handle)))

    def close(self):
        if self.job:
            self.windows.CloseHandle(self.job)
            self.job = None
        elif not WINDOWS:
            import signal
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, signal.SIGKILL)


def python():
    """The Python that runs this. Of the one without a window on Windows, the usual one beside it: only that gives its programs an output."""
    own = Path(sys.executable)
    usual = own.with_name("python.exe")
    return str(usual) if own.name.lower() == "pythonw.exe" and usual.exists() else sys.executable


def launch(run, slow=None, **options):
    """Starts a command of the settings: a text through the shell, a list without one. python is the Python that runs this."""
    if isinstance(run, str):
        ready = run if WINDOWS else ["/bin/sh", "-c", run]
    else:
        ready = [python() if run[0] == "python" else run[0] if "/" in run[0] or "\\" in run[0] else shutil.which(run[0]) or run[0], *run[1:]]
    if WINDOWS:
        if slow is not None:
            options["creationflags"] = subprocess.CREATE_NO_WINDOW | (subprocess.IDLE_PRIORITY_CLASS if slow else subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        return subprocess.Popen(ready, shell=isinstance(run, str), **options)
    return subprocess.Popen(["nice", "-n", "19" if slow else "5", *ready] if slow is not None else ready, start_new_session=True, **options)


# ---------------------------------------------------------------- Turns to build

# Every build of this computer that runs or waits has a ticket: a file that its program holds open, named after the time of asking and the
# process, so that they stand in order. If the program is killed, nobody holds it, and the next one that looks clears it away. In it:
#     checkout|is it the main one|time of asking|small, big or landing      and once it builds      |second since 1970 when that began
# The panel reads them too: change both together. A ticket that ends after the time is of a program from before there were kinds: it builds
# if it is one of the first two. After the time of asking there may be marks, each behind a semicolon, that older programs do not read: a turn
# for another program says there how many minutes it may take, and whether it is a measurement. Both kinds say whether it goes first.


def ticket_folder(settings):
    return CACHE / settings.builds.folder


class Ticket:
    """Others can read it while it is held, but not remove it."""

    def __init__(self, file):
        self.file, self.stream, self.second = file, open_alone(file, ticket=True), None

    def write(self, said):
        self.stream.write(said.encode())

    def close(self):
        self.stream.close()
        with contextlib.suppress(OSError):      # another one reads it just now, or has cleared it away
            self.file.unlink()
        if self.second:
            self.second.close()


def open_alone(file, ticket):
    """A ticket, or else a file for one program at a time."""
    if WINDOWS:
        import msvcrt
        windows = ctypes.WinDLL("kernel32", use_last_error=True)
        windows.CreateFileW.restype = ctypes.c_void_p
        # Write, others may read, only a new one. Or: read and write, nobody else, new or old.
        handle = windows.CreateFileW(str(file), *((0x40000000, 1, None, 1) if ticket else (0xC0000000, 0, None, 4)), 0x80, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return open(msvcrt.open_osfhandle(handle, os.O_BINARY), "wb" if ticket else "r+b", buffering=0)
    import fcntl
    if not ticket:
        held = open(file, "a+b", buffering=0)
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            held.close()
            raise
        return held
    new = file.with_name(f"new-{file.name}")        # under its real name only when it is held, or another one would clear it away
    held = open(new, "xb", buffering=0)
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    new.rename(file)
    return held


def clear_away(file):
    """Works only for a ticket that nobody holds, as after a power cut."""
    if not WINDOWS:
        import fcntl
        with open(file, "rb") as held:
            fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
    file.unlink()


def tickets(folder, clear=False):
    """Who builds and who waits to, in the order they asked."""
    found = []
    for file in sorted(folder.glob("*-*")):
        if not re.fullmatch(r"\d{19}-\d+", file.name):
            continue
        if clear:
            with contextlib.suppress(OSError):
                clear_away(file)
                continue
        try:
            root, is_main, asked, *more = file.read_text("utf-8").split("|")
        except (OSError, ValueError):       # it has just ended, or just begun
            continue
        ticks, process = file.name.split("-")
        if not clear and not is_running(int(process)):
            continue
        _, *marks = asked.split(";")
        may_take = next((float(each[8:]) for each in marks if re.fullmatch(r"minutes=[\d.]+", each)), None)
        one = SimpleNamespace(name=file.name, root=root, main=is_main == "True", kind=more[0] if more else None, asked=(int(ticks) - EPOCH) / 10 ** 7,
                              minutes=may_take, alone="alone" in marks, kept="kept" in marks, first="first" in marks,
                              began=int(more[1]) if len(more) > 1 else None)
        one.builds = bool(one.began) if more else not any(same(each.root, root) for each in found) and (one.main or sum(not each.main for each in found) < 2)
        found.append(one)
    return found


EPOCH = 621355968000000000      # 1970 in the ticks of .NET, which count from the year 1 in tenths of a microsecond


def is_first(ticket):
    return getattr(ticket, "first", False)


def in_line(queue):
    """The tickets in the order of the line: whoever goes first stands before all others that wait, but behind those of its kind. Whoever runs keeps
    the place that comes from the time of asking. A ticket of an older program that needs nothing may hold the line for a measurement, as they
    did it then: nobody is put before such a one."""
    found = [each for each in queue if each.builds or not is_first(each)]
    for one in queue:
        if one.builds or not is_first(one):
            continue
        behind = max((place for place, each in enumerate(found, 1) if not each.builds and each.name < one.name and
                      (is_first(each) or each.kind == "0" and getattr(each, "minutes", None) is None and not is_alone(each))), default=0)
        found.insert(next((place for place, each in enumerate(found) if place >= behind and not each.builds), len(found)), one)
    return found


def same_before(queue, one):
    """Whether the same checkout stands in the line before this ticket."""
    return any(same(other.root, one.root) for other in queue[:queue.index(one)])


def same(one, other):
    return one.lower() == other.lower() if WINDOWS else one == other


def whose_turn(queue, mine, rules):
    """For one ticket: yes, no, or if there is room."""
    me = next((each for each in queue if each.name == mine), None)
    if not me:
        return "no"
    before = queue[:queue.index(me)]
    if any(same(each.root, me.root) for each in before):        # the same checkout never twice at once
        return "no"
    if me.main or me.kind == "landing" or sum(not each.main for each in before) < rules.always:
        return "yes"
    if any(each.main and each.builds for each in queue) or sum(each.builds for each in queue) >= rules.at_most:
        return "no"
    # Whoever goes first, then small ones, then in order. Not one whose checkout is building.
    could = [each for each in queue if not each.builds and each.kind in ("small", "big") and not same_before(queue, each)]
    return "if there is room" if could and min(could, key=lambda each: (not is_first(each), each.kind != "small")) is me else "no"


def since_start(folder):
    """Seconds since the last build started."""
    try:
        return time.time() - (folder / "start/last").stat().st_mtime
    except OSError:
        return float("inf")


class NotAlone(Exception):
    """Something without a turn would spoil the measurement, and does not end."""


class Gone(Exception):
    """Whoever asked for the build has ended."""


def take_turn(checkout, kind, settings, tell, asker=None, first_of_all=False):
    """Waits until it is the turn of this checkout, and returns the ticket: closing it ends the turn."""
    folder, rules = ticket_folder(settings), settings.builds
    (folder / "start").mkdir(parents=True, exist_ok=True)
    mine = f"{time.time_ns() // 100 + EPOCH:019}-{os.getpid()}"
    held = Ticket(folder / mine)
    try:
        held.write(f"{checkout}|{same(str(checkout), str(MAIN))}|{time.strftime('%H:%M')}{';first' * first_of_all}|{kind}")
        told, good, first, calm = None, 0, None, 0
        while True:
            if asker and not is_running(asker):
                raise Gone
            queue = in_line(tickets(folder, clear=True))
            turn = whose_turn(queue, mine, rules)
            # For the panel, which cannot ask Windows for it itself. One of those who wait writes it every ten seconds.
            shown = folder / "start/reserved"
            if turn != "no" or not shown.exists() or time.time() - shown.stat().st_mtime > 10:
                with contextlib.suppress(OSError):      # another one writes it
                    shown.write_text(str(memory()[1]), "utf-8")
            if turn == "if there is room":
                needs = getattr(rules, kind)
                has_room = memory()[0] >= needs.free_gb and since_start(folder) >= needs.seconds and processor() <= needs.load
                good = good + 1 if has_room and not is_wanted_elsewhere(settings.slow_while) else 0
            else:
                good = 0
            # The owner's build waits for nobody, and a landing has looked already. Whoever has waited long enough goes on when nobody else builds.
            free_to_go = kind == "landing" or same(str(checkout), str(MAIN)) or not settings.limit.free_gb
            short = None if free_to_go or turn == "no" else lack_of_memory(settings, mine)
            first = first or (time.time() if short else None)
            late = short and time.time() - first >= settings.limit.patience * MINUTE and not any(each.builds for each in queue)
            calm = 0 if short else calm + 1
            # Twice in a row, as the load jumps.
            if (turn == "yes" or good >= 2) and (free_to_go or late or calm >= 2) and start_turn(
                    held, mine, turn, folder, rules, None if free_to_go or late else lambda: lack_of_memory(settings, mine)):
                if late:
                    tell(f"No room for {settings.limit.patience:g} minutes, so it goes on all the same: {short}.")
                return held
            now = ", ".join(("a landing" if each.kind == "landing" else re.split(r"[\\/]", each.root)[-1]) +
                            (f" since {time.strftime('%H:%M', time.localtime(each.began))}" if each.began else "") for each in queue if each.builds)
            say_ = (f"Waiting for a turn to build, {sum(not each.builds for each in queue[:next((place for place, each in enumerate(queue) if each.name == mine), 0)])} waiting before this one. "
                    f"Building now: {now or 'nobody'}. {f'{short[0].upper()}{short[1:]}. ' if short else ''}To see them all: {CALL} status")
            if (plain := re.sub(r"[\d.]+ GB", "", say_)) != told:
                tell(say_)
                told = plain
            time.sleep(0.7)
    except BaseException:
        held.close()
        raise


@contextlib.contextmanager
def one_start(folder):
    """One start at a time, so two never take the same place. In it: the file whose time is that of the last start."""
    while True:
        try:
            last = open_alone(folder / "start/last", ticket=False)
            break
        except OSError:
            time.sleep(0.1)
    try:
        yield last
    finally:
        last.close()


def begins(held, last):
    held.write(f"|{int(time.time())}")
    last.truncate(0)
    last.seek(0)
    last.write(b"\x01")


def start_turn(held, mine, turn, folder, rules, short=None):
    """Looks again whether it is still the turn, and lets a moment pass between two starts: some build tools do not bear to be started twice
    in the same one."""
    with one_start(folder) as last:
        used, left = last.seek(0, 2), rules.gap - since_start(folder)
        if turn != "yes" and used and left > 0:     # somebody else has just started: is there still room?
            return False
        if whose_turn(in_line(tickets(folder, clear=True)), mine, rules) not in (turn, "yes") or short and short():
            return False
        if used and 0 < left <= rules.gap:
            time.sleep(left)
        begins(held, last)
        return True


def build(small, asker, words):
    """The build of this checkout, or another command in its place, when it is its turn. Returns its exit code."""
    top, settings = checkout_here(), settings_here()
    run = words or settings.build and settings.build.run
    if not run:
        sys.exit(f"{FILE} does not say how to build. Name a command after --, or set build.")
    options = {"env": {**os.environ, "OUROBOROS_TURN": str(top)}, "cwd": None if words else top}
    if same(os.environ.get("OUROBOROS_TURN", ""), str(top)):        # a landing or this very command has asked already
        return launch(run, **options).wait()
    kind = "landing" if same(str(top)[:len(str(PLACE)) + 1], f"{PLACE}{os.sep}") else "small" if small else "big"
    if kind == "landing" or not same(str(top), str(MAIN)):
        leave_room(settings.limit.processor)
    try:
        held = take_turn(top, kind, settings, lambda line: print(line, flush=True), asker or os.getppid(),
                         kind != "landing" and checkout_goes_first(settings, top))
    except Gone:
        return 1
    with contextlib.closing(held):
        process = launch(run, **options)
        leash = Leash(process)
        try:
            return process.wait()
        except KeyboardInterrupt:
            return 130
        finally:
            leash.close()
            process.wait()


# ---------------------------------------------------------------- Turns for other heavy programs
#
# Such as games that draw, and whatever else needs the graphics card. Each kind has a name, rules in the settings, and tickets like those of
# the builds in a folder of its own; in place of small or big they say how many GB of the card's memory the program needs. The order is strict,
# but for one case. With big_gb the last place is only for small ones, and a big one often finds no room on the card: while the first one that waits
# is big and cannot start for one of these reasons, small ones may pass it, in their own order. After pass_big minutes nobody does any more, or it
# would never find room. A small one is never passed by anybody.
#
# A measurement (--alone) begins when nothing else runs, and nobody begins beside it. While it waits for those who run, one behind it may start only
# if its minutes end before those of the one that runs longest: so the latest moment at which the measurement begins never moves, however many
# pass. The same holds for work that goes first ([first] in the settings) and finds no room: whoever would end in time may use the free places.
# A measurement has two tickets, side by side. The second one never starts: programs from before there were measurements do not know them, but they
# pass no small one that waits. Such a program does not say how long it may take either, so while only such ones run nobody passes.


def turn_folder(settings, name):
    return ticket_folder(settings) / "turns" / name


def is_big(ticket, rule):
    return rule.big_gb is not None and float(ticket.kind or 0) >= rule.big_gb


def first_to_wait(queue):
    """Whoever is next. Not one whose checkout has a turn, or stands before it already."""
    return next((each for each in queue if not each.builds and not same_before(queue, each)), None)


def first_since(folder, big):
    """Since when a big one is the first to wait. Whoever sees it writes that down, so that everybody goes by the same time."""
    start = folder / "start"
    file = start / f"first-{big.name}"
    with contextlib.suppress(OSError):
        return file.stat().st_mtime
    with contextlib.suppress(OSError):
        for old in start.glob("first-*"):
            if not (folder / old.name.removeprefix("first-")).exists():
                old.unlink()
        file.open("x").close()
    return time.time()


def is_alone(ticket):
    """Whether it is a measurement, or the second ticket of one."""
    return getattr(ticket, "alone", False)


def all_end_by(queue):
    """When the last one of those who run has ended for certain, or None if none of them says it."""
    return max((each.began + each.minutes * MINUTE for each in queue if each.builds and getattr(each, "minutes", None) is not None), default=None)


def who_may_pass(queue):
    """For whoever reads why somebody waits whom only short ones may pass."""
    end = all_end_by(queue)
    return f"; who has ended by {time.strftime('%H:%M', time.localtime(end))} may start before it" if end and end > time.time() else ""


def ends_before_them(queue, one, rule):
    """Whether this one, if it starts now, has ended for certain before the last one of those who run."""
    end = all_end_by(queue)
    return end is not None and time.time() + (rule.minutes if getattr(one, "minutes", None) is None else one.minutes) * MINUTE <= end


def may_be_passed(folder, queue, big, rule, limit, alone):
    """Whether another one may start before this one, which is the first to wait and is big or goes first: only if that takes no place that it could
    have itself."""
    if not is_first(big) and time.time() - first_since(folder, big) >= rule.pass_big * MINUTE:
        return False
    return bool(must_wait(queue, big.name, rule, alone) or full_card(queue, rule, limit, float(big.kind), card()))


def until_when(folder, big, rule):
    """For whoever reads why a big one waits: how long small ones may still go before it."""
    end = first_since(folder, big) + rule.pass_big * MINUTE
    return f"small ones may pass it until {time.strftime('%H:%M', time.localtime(end))}" if time.time() < end else "nobody passes it any more"


def must_wait(queue, mine, rule, alone, passes=lambda big: False):
    """Why it is not the turn of this ticket, in a few words, or None. With alone nobody starts beside another one. passes says whether small ones
    may go before the big one that is the first to wait."""
    me = next((each for each in queue if each.name == mine), None)
    if not me:
        return "its ticket is gone"
    before = queue[:queue.index(me)]
    if any(same(each.root, me.root) for each in before):
        return "this checkout has a turn already"
    if measures := next((name_of_build(each) for each in queue if each.builds and is_alone(each)), None):
        return f"{measures} measures alone"
    ahead = [each for each in before if not each.builds and not same_before(before, each)]
    if ahead and not is_alone(me) and not is_first(me) and (is_alone(ahead[0]) or is_first(ahead[0]) and passes(ahead[0])):
        if not ends_before_them(queue, me, rule):
            return f"{name_of_build(ahead[0])} {'measures alone' if is_alone(ahead[0]) else 'goes'} next, and this one could end later than those who run now"
        # Whoever may not pass starts later than that one in any case, so it loses nothing.
        ahead = [each for each in ahead if not is_alone(each) and not is_first(each) and ends_before_them(queue, each, rule)]
    if ahead:
        if is_big(me, rule) or not all(is_big(each, rule) for each in ahead) or not passes(ahead[0]):
            return f"{sum(not getattr(each, 'kept', False) for each in ahead)} waiting before this one"
    running = [name_of_build(each) for each in queue if each.builds]
    if is_alone(me) and running:
        return f"it measures alone, and {' and '.join(running)} {'is' if len(running) == 1 else 'are'} running{who_may_pass(queue)}"
    if len(running) >= (1 if alone else rule.at_most):
        return f"{' and '.join(running)} {'is' if len(running) == 1 else 'are'} running"
    if is_big(me, rule):
        if len(big := [name_of_build(each) for each in queue if each.builds and is_big(each, rule)]) >= rule.at_most_big:
            return f"it is big, and so {'is' if len(big) == 1 else 'are'} {' and '.join(big)}, which {'is' if len(big) == 1 else 'are'} running"
        if running and len(running) >= rule.at_most - 1:
            return "it is big, and the last place is for small ones"
    return None


def just_started(queue, rule, since):
    return any(each.builds for each in queue) and since < rule.seconds


def full_card(queue, rule, limit, needs, has):
    """Whether its memory has no room for so many GB, in a few words, or None."""
    if not needs or not has:
        return None
    _, used, there = has
    # A program may take its memory only a minute after its start: until the card shows it, what it has said counts.
    said = sum(float(each.kind or 0) for each in queue if each.builds) if rule.big_gb is not None else 0
    if said > used and said + needs > there * limit.card_memory / 100:
        return f"the graphics card is full: those running now need {said:.0f} of {there:.0f} GB, {needs:g} more are needed"
    if used + needs > there * limit.card_memory / 100:
        return f"the graphics card is full: {used:.0f} of {there:.0f} GB are in use, {needs:g} more are needed"
    return None


def lacks(queue, rule, limit, needs, since):
    """What the computer lacks for one more, in a few words, or None."""
    if just_started(queue, rule, since):
        return "another one has just started"
    if (free := memory()[0]) < rule.free_gb:
        return f"memory is short: {free:.0f} GB are free, {rule.free_gb:g} are needed"
    if has := card():
        if full := full_card(queue, rule, limit, needs, has):
            return full
        if has[0] > rule.card_load:
            return f"the graphics card is busy: {has[0]:.0f} %"
    return f"the processor is busy: {load:.0f} %" if (load := processor()) > rule.load else None


def worktree_called(name):
    """The folder of this name that this runs in, if it is a worktree: whoever gives a turn the name of their own worktree means that one. None if
    there is none."""
    here = Path.cwd()
    return next((each for each in (here, *here.parents) if same(each.name, name) and (each / ".git").exists() and not re.search(r"[|;\n]", str(each))), None)


def wait_for_turn(name, settings, who, needs, gone, tell, minutes=None, measures=False, first_of_all=False, worktree=None):
    """Returns the ticket: closing it ends the turn. minutes is how long it may take at most, and measures whether it has to be alone. worktree is the one
    that who is the name of, for whoever shows the turns: the order does not ask for it. Whoever is the next one, and finds no room for as long as the rule has patience, goes on as soon
    as no other one runs: what fills the computer then does not know these turns, and may stay for hours. New rules on main count at once also for those
    who wait already, as everybody waits for the first one."""
    folder, rule = turn_folder(settings, name), settings.turns[name]
    (folder / "start").mkdir(parents=True, exist_ok=True)
    now = time.time_ns() // 100 + EPOCH
    mine = f"{now:019}-{os.getpid()}"
    held = Ticket(folder / mine)
    try:
        held.write(f"{who}|False|{time.strftime('%H:%M')};minutes={rule.minutes if minutes is None else minutes:.10g}{';alone' * measures}{';first' * first_of_all}{f';from={worktree}' if worktree else ''}|{needs:g}")
        if measures:
            held.second = Ticket(folder / f"{now + 1:019}-{os.getpid()}")
            held.second.write(f"kept free by {re.split(r'[\\/]', who)[-1]}|False|{time.strftime('%H:%M')};alone;kept{';first' * first_of_all}|0")
        first, good, told, at, alone, looked, shown = None, 0, None, 0, False, 0, None

        def passes(big):
            return may_be_passed(folder, queue, big, rule, settings.limit, alone)

        while True:
            if gone():
                raise Gone
            if time.time() - looked > 10:       # it takes a second
                alone, looked, main = is_wanted_elsewhere(settings.slow_while), time.time(), settings_of_main()
                if name in main.turns:
                    settings, rule = main, main.turns[name]
            queue = in_line(tickets(folder, clear=True))
            next_one = first_to_wait(queue)
            big = next_one if next_one and is_big(next_one, rule) and not is_first(next_one) else None
            if big:
                first_since(folder, big)
            why, late = must_wait(queue, mine, rule, alone, passes), False
            others = bool(why)
            if why:
                good = 0
            else:
                first = first or time.time()
                why = lack_of_memory(settings) or lacks(queue, rule, settings.limit, needs, since_start(folder)) or measures and disturbance(rule.disturbs) or None
                if why and measures and time.time() - first >= rule.give_up * MINUTE:       # everybody else waits for it
                    raise NotAlone(why)
                good = 0 if why else good + 1       # twice in a row, as the load jumps
                late = why and time.time() - first >= rule.patience * MINUTE and not any(each.builds for each in queue)
                if good >= 2 or late:
                    with one_start(folder) as last:
                        # Looked at again, as another one may have begun since: what it needs does not show yet.
                        queue = in_line(tickets(folder, clear=True))
                        if not must_wait(queue, mine, rule, alone, passes) and not just_started(queue, rule, since_start(folder)):
                            begins(held, last)
                            if late:
                                tell(f"No room for {rule.patience:g} minutes, so it goes on all the same, alone: {why}.")
                            return held
            if next_one and next_one.name == mine:
                if why and big:
                    why += f"; {until_when(folder, big, rule)}"
                # For the panel. That others are running shows by itself.
                if (says := why if big or measures or not others else None) != shown:
                    with contextlib.suppress(OSError):      # it only shows something, so it must not cost anybody the turn
                        write_json(folder / "start/why", {"ticket": mine, "why": says})
                        shown = says
            kind = re.sub(r"\d+", "", why or "")
            if why and (kind != told or time.time() - at > MINUTE):
                longest = f" It gives up after {rule.give_up:g} minutes." if first and measures else f" At the latest after {rule.patience:g} minutes, if no other one runs." if first else ""
                tell(f"Waiting for the turn {name}: {why}.{longest}")
                told, at = kind, time.time()
            time.sleep(1)
    except BaseException:
        held.close()
        raise


class Listener:
    """For --hold: the program that asked speaks through our input. A line with a process id means that the turn lasts until that one has ended."""

    def __init__(self):
        self.ended, self.process = False, None
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        with contextlib.suppress(OSError, ValueError):
            while line := os.read(0, 100):
                if found := re.search(rb"\d+", line):
                    self.process = int(found[0])
        self.ended = True

    def gone(self):
        return not is_running(self.process) if self.process else self.ended


def turn(name, words, hold, asker, who, needs, minutes, measures=False):
    """Runs a command when it is its turn and returns its exit code. With hold: says TURN, and keeps the turn for whoever has asked. With measures
    nothing else that takes turns runs meanwhile."""
    settings = settings_here()
    if name not in settings.turns:
        sys.exit(f"{FILE} has no turn of this name." + (f" There are: {', '.join(settings.turns)}." if settings.turns else " It would be a table [turns.name]."))
    if bool(words) == hold:
        sys.exit("Either a command after --, or --hold.")
    rule, listener = settings.turns[name], Listener() if hold else None
    worktree = worktree_called(who) if who else None
    who, needs, minutes = re.sub(r"[|\s]+", " ", who or str(checkout_here())), 0 if measures else rule.card_gb if needs is None else needs, rule.minutes if minutes is None else minutes
    leave_room(settings.limit.processor)
    has = [each for each in os.environ.get("OUROBOROS_TURNS", "").split(",") if each]
    if measures and name in has and "alone" not in has:     # it would wait for the turn that it is in
        sys.exit(f"This is inside a usual turn, so it cannot be alone. Ask for the whole of it: {CALL} turn {name} --alone")

    def gone():
        # Whoever has named a process may go.
        return not (listener and listener.process) and bool(asker) and not is_running(asker) or bool(listener) and listener.gone()

    def tell(line):
        with contextlib.suppress(OSError):
            print(line, flush=True)

    try:        # within a turn of that name nobody asks for another one
        held = contextlib.nullcontext() if name in has else contextlib.closing(wait_for_turn(name, settings, who, needs, gone, tell, minutes, measures,
                                                                                                          checkout_goes_first(settings, checkout_here()), worktree))
    except Gone:
        return 1
    except NotAlone as why:
        tell(f"NOT MEASURED: {why}, and that did not end within {rule.give_up:g} minutes. Try again later.")
        return 1
    with held:
        end = time.time() + minutes * MINUTE
        if hold:
            tell("TURN")
            while not gone() and time.time() < end:
                time.sleep(0.5)
            if not gone():
                tell(f"The turn is over after {minutes:g} minutes.")
            return 0
        process = launch(words, False, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr, env={**os.environ, "OUROBOROS_TURNS": ",".join([*has, name, *["alone"] * measures])})
        leash = Leash(process)
        try:
            return process.wait(max(1, end - time.time()))
        except subprocess.TimeoutExpired:
            tell(f"Not done after {minutes:g} minutes, so it was ended.")
            return 1
        except KeyboardInterrupt:
            return 130
        finally:
            leash.close()
            process.wait()


def as_they_go(queue):
    """Who has the turn, then who waits in the order they get it: whoever has asked several times keeps nobody else waiting with the later ones."""
    return sorted(queue, key=lambda each: (not each.builds, same_before(queue, each)))


def turns():
    """For status: of each kind the name, who runs now or waits, and why the first one waits."""
    settings, found = settings_of_main(), []
    for name, rule in settings.turns.items():
        queue = in_line(tickets(folder := turn_folder(settings, name)))
        first = next((each for each in queue if not each.builds and not must_wait(queue, each.name, rule, False)), None)
        why = first and (lack_of_memory(settings) or lacks(queue, rule, settings.limit, float(first.kind or 0), since_start(folder)) or "it is the next one")
        # That others are running shows by itself. That a place is free, but not for a big one, does not.
        if (first := first_to_wait(queue)) and is_alone(first):
            why = why or must_wait(queue, first.name, rule, False)
        elif first and is_first(first):
            why = f"{why or must_wait(queue, first.name, rule, False)}{who_may_pass(queue)}"
        elif first and is_big(first, rule):
            why = f"{why or must_wait(queue, first.name, rule, False)}; {until_when(folder, first, rule)}"
        found += [(name, as_they_go([each for each in queue if not each.kept]), why)] if queue else []
    return found


def turns_as_written():
    """The same for the live view, which only reads and must cost nothing. Why the first one waits, it has written down itself; an older program
    did not, and then it is what the line shows."""
    settings, found = settings_of_main(), []
    for name, rule in settings.turns.items():
        queue, why = in_line(tickets(folder := turn_folder(settings, name))), None
        if first := first_to_wait(queue):
            said = read_json(folder / "start/why") or {}
            why = said.get("why") if said.get("ticket") == first.name else None
            if not why and (is_alone(first) or is_first(first) or is_big(first, rule)):
                why = must_wait(queue, first.name, rule, False)
        found += [(name, as_they_go([each for each in queue if not each.kept]), why)] if queue else []
    return found


# ---------------------------------------------------------------- The commits that become main


def carefully(written=None):
    """Options for the worktrees of the queue: no hooks, and generated files never collide."""
    attributes = HOME / "attributes"
    if written is not None:
        attributes.write_text("".join(f"{json.dumps(name)} merge=generated\n" for name in written), "utf-8")
    return ["-c", f"core.hooksPath={(HOME / 'no-hooks').as_posix()}", "-c", f"core.attributesFile={attributes.as_posix()}",
            "-c", "merge.generated.driver=true", "-c", "commit.gpgSign=false", "-c", "rebase.autoStash=false", "-c", "advice.detachedHead=false"]


def start_of(commit, onto):
    """The commit after which the branch's own work starts. If its older part has landed, that part stands on main as other
    commits, and only what came after it is new."""
    best = git("merge-base", commit, onto, at=COMMON)
    count = int(git("rev-list", "--count", f"{best}..{commit}", at=COMMON))
    for old in landed_before():
        # Not if the branch has followed main since.
        if old["commit"] != best and is_in(old["commit"], commit) and not is_in(old["tip"], commit) and is_in(old["tip"], onto):
            left = int(git("rev-list", "--count", f"{old['commit']}..{commit}", f"^{best}", at=COMMON))
            if left < count:
                best, count = old["commit"], left
    return best


def onto_main(entry, onto, written):
    """The branch's commits on top of another commit. Works in a worktree without files, so the one that builds sees only the end."""
    commit = entry["commit"]
    if try_git("cat-file", "-e", f"{commit}^{{commit}}", at=COMMON).returncode:
        raise Out("rebase", "the commit is gone", "The commit handed in is gone. Hand the branch in again.")
    start = start_of(commit, onto)
    if start == commit:
        return onto
    options = carefully(written)
    merged = try_git(*options, "merge-tree", "--write-tree", "--name-only", "--no-messages", f"--merge-base={start}", onto, commit, at=SKETCH)
    if merged.returncode not in (0, 1):
        raise Later(f"git could not compare the branch with {BRANCH}: {merged.stderr.strip()}")
    tree, *collide = merged.stdout.split("\n\n")[0].splitlines()
    rebased = try_git(*options, "-c", "core.sparseCheckout=true", "rebase", "--no-fork-point", "--empty=drop", "--onto", onto, start, commit, at=SKETCH)
    if rebased.returncode:
        collide = collide or names("diff", "--name-only", "--diff-filter=U", at=SKETCH)
        try_git(*options, "-c", "core.sparseCheckout=true", "rebase", "--abort", at=SKETCH)
        tip = None
    else:
        tip = git("rev-parse", "HEAD", at=SKETCH)
    if merged.returncode == 0:
        but_generated = pathspecs(written, "exclude,glob")
        if tip and try_git("diff", "--quiet", tree, tip, "--", ".", *but_generated, at=SKETCH).returncode == 0:
            return tip
        # A rebase leaves out merges, and with them what was solved in one. The content is that of a merge, as one commit.
        return as_one_commit(tree, onto, start, commit)
    if tip and not git("rev-list", "--merges", f"{start}..{commit}", "--not", onto, at=COMMON):
        return tip
    raise Out("rebase", f"collides in {len(collide)} files" if len(collide) > 1 else f"collides in {Path(collide[0]).name}", f"It collides with {BRANCH} in:\n" + "\n".join(f"  {name}" for name in collide) +
              f"\nPut the branch onto {BRANCH}, solve it, check it, and hand it in again:\n"
              f"  git rebase {f'--onto {BRANCH} {start[:10]}' if start != git('merge-base', commit, onto, at=COMMON) else BRANCH}\n" +
              (f"If one of these collides too, take either side, as the queue writes them again: {', '.join(written)}" if written else ""))


def as_one_commit(tree, onto, start, commit):
    # The last one of the branch itself: what its merges took in from main is not its work.
    last = git("log", "-1", "--no-merges", "--format=%H", f"{start}..{commit}", "--not", onto, at=COMMON) or commit
    message = git("log", "-1", "--format=%B", last, at=COMMON)
    originals = raw_git("log", "--no-merges", "--reverse", "--format=  %h %s", f"{start}..{commit}", "--not", onto, at=COMMON)
    author = git("log", "-1", "--format=%an%n%ae%n%aI", last, at=COMMON).splitlines()
    text = f"{message}\n\nOne commit in place of these, whose merges no rebase can repeat:\n{originals}"
    made = subprocess.run(["git", "commit-tree", tree, "-p", onto, "-F", "-"], cwd=SKETCH, input=text, capture_output=True, encoding="utf-8", check=True,
                          env={**clean_environment(), **dict(zip(("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE"), author))}, **QUIET)
    return made.stdout.strip()


# ---------------------------------------------------------------- Programs of the checks

COUNTED = []            # where the tests that run write how far they are


def count_tests():
    """How many tests of how many are done, from what they write meanwhile. None if the settings do not say how to read it."""
    done = every = 0
    for one in COUNTED:
        for file in one.files:
            with contextlib.suppress(OSError):
                said = file.read_text("utf-8-sig", "replace")
                done += len(one.done.findall(said))
                every += last_number(one.all, said)
    return {"done": done, "all": max(every, done)} if COUNTED else None


def last_number(wanted, said):
    found = [each for each in wanted.findall(said) if each.isdigit()] if wanted else []
    return int(found[-1]) if found else 0


class Checks:
    """Every check of one state of the project, with one log."""

    def __init__(self, log, settings):
        self.log, self.settings, self.faults, self.guard = log, settings, [], threading.Lock()
        self.slow = is_wanted_elsewhere(settings.slow_while)
        self.of_main = settings_of_main()       # the limit is for the whole computer, so that of a branch does not count
        log.write_text("", "utf-8")
        shutil.rmtree(HOME / "running", ignore_errors=True)
        (HOME / "running").mkdir(exist_ok=True)

    def wait_for_memory(self):
        """Before a build or the tests. Never longer than the patience of the settings, or nothing would land any more."""
        first, calm, told = time.time(), 0, False
        while self.of_main.limit.free_gb and calm < 2:
            short = lack_of_memory(self.of_main)
            if short and time.time() - first >= self.of_main.limit.patience * MINUTE:
                say(f"  no room for {self.of_main.limit.patience:g} minutes, so it goes on all the same: {short}")
                break
            calm = 0 if short else calm + 1
            if short and not told:
                say(f"  waits, as {short}")
                told = True
            with SHOWN:
                NOW["short"] = short
            time.sleep(1)
        with SHOWN:
            NOW.pop("short", None)

    def output(self, what):
        """The file that a program writes what it says to, while it runs."""
        return HOME / "running" / f"{re.sub(r'[^A-Za-z0-9]+', '-', what)[:60]}-{hashlib.sha1(what.encode()).hexdigest()[:6]}.txt"

    def run(self, what, run, minutes):
        """Returns whether it went well, and what it said."""
        began = time.monotonic()
        environment = {**clean_environment(), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "OUROBOROS_TURN": str(WORK),
                       **{name: value.replace("{pid}", str(os.getpid())) for name, value in self.settings.environment.items()}}
        with open(self.output(what), "wb") as file:
            try:
                process = launch(run, self.slow, cwd=WORK, env=environment, stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT)
            except OSError as problem:
                said = f"{run if isinstance(run, str) else run[0]} cannot be started: {problem}"
                if is_own_fault(problem):
                    return False, said
                raise Later(said) from None
            leash, late = Leash(process), False
            try:
                process.wait(minutes * MINUTE)
            except subprocess.TimeoutExpired:
                late = True
            leash.close()
            process.wait()
        said = self.output(what).read_text("utf-8", "replace")
        seconds = time.monotonic() - began
        say(f"  {seconds:6.1f} s  {what}{'' if process.returncode == 0 else ': not good'}")
        with self.guard, open(self.log, "a", encoding="utf-8") as file:
            file.write(f"======== {what}: {seconds:.0f} s, exit code {process.returncode}{', stopped as it took too long' if late else ''}\n{said}\n")
        if late:
            raise Later(f"{what} took more than {minutes:g} minutes. Log: {self.log}")
        if why := ended_from_outside(process.returncode):
            raise Later(f"{what} says nothing about the branch: {why}. Log: {self.log}")
        return process.returncode == 0, said

    def fault(self, step, reason, said, show=None):
        lines = [line.strip()[:300] for line in said.splitlines() if show and show.search(line)]
        with self.guard:
            self.faults.append((step, reason, f"{reason[0].upper() + reason[1:]}:\n" + "\n".join(f"  {line}" for line in (lines or said.strip().splitlines()[-10:])[:20])))

    # ---- What has to be true

    def build(self):
        one = self.settings.build
        if not one:
            return True
        # The same code is not built again, so nobody waits for the builds of others then.
        code, built = try_git("rev-parse", *(f"HEAD:{name}" for name in one.inputs), at=WORK) if one.inputs else None, HOME / "built.txt"
        code = code.stdout.strip() if code and code.returncode == 0 else None
        if code and built.exists() and built.read_text("utf-8") == code:
            return True
        built.unlink(missing_ok=True)
        with contextlib.closing(take_turn(WORK, "landing", self.settings, lambda line: say(f"  {line}"))):
            good, said = self.run("build", one.run, one.minutes)
        busy = next((line.strip() for line in said.splitlines() if one.later.search(line)), None) if one.later and not good else None
        if busy:
            raise Later(f"It cannot be built now: {busy[:300]}")
        if good and code:
            built.write_text(code, "utf-8")
        if not good:
            self.fault("build", "it does not build", said, one.show)
        return good

    def log_of(self, one, group):
        return WORK / one.log.replace("{name}", group) if one.log else self.output(self.name_of(one, group))

    def name_of(self, one, group):
        return f"{one.name}: {group}" if one.groups else one.name

    def group(self, one, group, chosen):
        """Runs some tests, and returns whether that went well and the names it read: which failed, which ran, and which there are."""
        def fill(part):
            return part.replace("{tests}", one.join.join(chosen)).replace("{name}", group)
        if one.log:
            self.log_of(one, group).unlink(missing_ok=True)
        good, said = self.run(self.name_of(one, group), fill(one.run) if isinstance(one.run, str) else [fill(part) for part in one.run], one.minutes)
        whole = said
        if one.log:
            with contextlib.suppress(OSError):
                whole += "\n" + self.log_of(one, group).read_text("utf-8-sig", "replace")
        failed, listed, ran = ({name.strip() for name in each.findall(whole)} if each else set() for each in (one.failed, one.listed, one.ran))
        if failed or not good:
            self.fault("tests", "tests failed" if failed else one.fault or f"{one.name} failed", said, one.show)
        return SimpleNamespace(good=good and not failed, failed=failed, listed=listed, ran=ran, all=last_number(one.all, whole))

    def test(self, one):
        """In its groups, side by side as far as the computer has room."""
        groups = one.groups or {one.name: []}
        beside = 1 if self.slow else min(len(groups), one.side_by_side or len(groups), int(max(0, memory()[0] - self.of_main.limit.free_gb) // one.memory) if one.memory else len(groups))
        if beside <= 1 and one.groups and one.alone:
            groups = {"all": one.alone}
        for group in groups:        # else the count begins with that of the landing before
            self.log_of(one, group).unlink(missing_ok=True)
        if one.done:
            COUNTED.append(SimpleNamespace(files=[self.log_of(one, group) for group in groups], done=one.done, all=one.all))
        with concurrent.futures.ThreadPoolExecutor(max(1, beside)) as pool:
            answers = list(pool.map(lambda group: self.group(one, *group), groups.items()))
        failed, listed, ran = (set().union(*(getattr(each, name) for each in answers)) for name in ("failed", "listed", "ran"))
        if failed:
            every = len(listed) or sum(each.all for each in answers)
            words = f"{len(failed)} of {every} failed" if every else f"{len(failed)} failed"
            with self.guard:
                self.faults.insert(0, ("tests", words, f"{words}: {', '.join(sorted(failed)[:40])}"))
        if not one.listed or not all(each.good for each in answers):
            return
        if not listed:
            self.fault("tests", "no list of tests", "The tests do not say which there are, so nobody knows whether all ran.")
        elif left := listed - ran:
            if one.groups:
                left -= self.group(one, "left-over", sorted(left)).ran
            if left:
                self.fault("tests", f"{len(left)} did not run", ", ".join(sorted(left)))


def renew(checks, one):
    """Writes generated files again and puts them into the last commit."""
    named = ", ".join(one.files)
    good, said = checks.run(f"write {named}", one.run, one.minutes)
    # Also if only the line ends differ, as git calls the file changed until then.
    if not good or try_git("add", "-A", "--", *pathspecs(one.files), at=WORK).returncode:
        raise Out("build", "generated files fail", f"{named} could not be written again. Log: {checks.log}\n" + "\n".join(said.strip().splitlines()[-10:]))
    if try_git("diff", "--cached", "--quiet", "HEAD", "--", *pathspecs(one.files), at=WORK).returncode:
        git(*carefully(), "commit", "-q", "--amend", "--no-edit", at=WORK)
        say(f"  written again: {named}")


def pathspecs(files, kind="glob"):
    return [f":({kind}){name}" for name in files]


def known_good(mark):
    file = HOME / "passed.txt"
    return file.exists() and mark in file.read_text("utf-8").split()


def content_for_tests(settings):
    needs_none = fits(settings.no_build)
    lines = [line for line in raw_git("ls-tree", "-r", "-z", "HEAD", at=WORK).split("\0") if line and not needs_none(line.split("\t", 1)[1])]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def check(tip, base, log):
    """Returns the commit that has passed every check: the tip, with generated files as they have to be."""
    step("build")
    with timed("take the files"):
        git(*carefully(), "checkout", "-q", "--force", "--detach", tip, at=WORK)
        git("clean", "-fdq", at=WORK)
    try:
        settings = settings_of(tip)
    except Wrong as problem:
        raise Out("build", "the settings are wrong", str(problem)) from None
    if not settings:
        raise Out("build", "no settings", f"The project has no {FILE}, so nobody knows how to check it. To write one: {CALL} init")
    checks = Checks(log, settings)
    COUNTED.clear()
    # Whatever the last commit is, it must not be one that main has already.
    assert tip != base

    def touched(one):
        return not one.inputs or try_git("diff", "--quiet", base, "HEAD", "--", *one.inputs, *pathspecs(one.files), at=WORK).returncode

    for one in settings.generated:
        if not one.after_build and touched(one):
            renew(checks, one)
    if known_good(git("rev-parse", "HEAD^{tree}", at=WORK)):
        return git("rev-parse", "HEAD", at=WORK)
    with concurrent.futures.ThreadPoolExecutor(len(settings.test) + 1) as pool, timed("all checks"):
        aside, due = [], [one for one in settings.test if one.always]
        if not known_good(content_for_tests(settings)):
            checks.wait_for_memory()
            aside += [pool.submit(checks.test, one) for one in settings.test if one.early]
            due = [one for one in due if not one.early]
            if checks.build():
                for one in settings.generated:
                    if one.after_build and touched(one):
                        renew(checks, one)
                step("tests")
                checks.wait_for_memory()
                due = [one for one in settings.test if not one.early]
        aside += [pool.submit(checks.test, one) for one in due if one.beside]
        for one in due:
            if not one.beside:
                checks.test(one)
        for each in aside:
            each.result()
    if checks.faults:
        first = checks.faults[0]
        raise Out(first[0], first[1], "\n".join(said for _, _, said in checks.faults) + f"\nThe whole log: {log}")
    if changed := git("status", "--porcelain", at=WORK):
        raise Out("tests", "checks change files", f"The checks themselves change files of the project, or write some that git does not ignore:\n{changed}")
    with open(HOME / "passed.txt", "a", encoding="utf-8") as file:
        file.write(f"{git('rev-parse', 'HEAD^{tree}', at=WORK)} {content_for_tests(settings)}\n")
    return git("rev-parse", "HEAD", at=WORK)


# ---------------------------------------------------------------- Moving main


def main_is_here():
    """Whether the main checkout has main checked out, as it should."""
    return try_git("symbolic-ref", "-q", "HEAD", at=MAIN).stdout.strip() == REF


def is_as_in(commit, name):
    """Whether a file of the main checkout has the content of a commit, whatever its line ends."""
    there = try_git("rev-parse", f"{commit}:{name}", at=COMMON)
    if there.returncode:
        return not (MAIN / name).exists()
    return (MAIN / name).is_file() and try_git("hash-object", "--", name, at=MAIN).stdout.strip() == there.stdout.strip()


def in_the_way(base, tip):
    """Files of the main checkout that the landing would change and must not touch now, with the reason."""
    if not main_is_here():
        return []
    changed = names("diff", "--name-only", "--no-renames", base, tip, at=COMMON)
    there = set(names("ls-tree", "-r", "--name-only", base, at=COMMON))
    status = {line[3:] for line in names("--no-optional-locks", "status", "--porcelain", "--no-renames", "--untracked-files=no", at=MAIN)}
    problems = [f"{name} (changed and not committed)" for name in changed if name in status and not is_as_in(base, name)]
    for name in changed:
        file = MAIN / name
        if name not in there:
            if file.exists():
                problems.append(f"{name} (a file there that is not in git)")
        elif file.is_file():
            try:
                open(file, "r+b").close()
            except OSError:
                problems.append(f"{name} (open in another program)")
    return problems


def move_main(base, tip, entries):
    """Returns whether main is the tip now. Everything about it is written down first, so that a crash can be tidied up."""
    with Lock("state"):
        if not all(still_waits(entry) for entry in entries) or git("rev-parse", REF, at=COMMON) != base:
            say("  main moved or a branch was taken out meanwhile: once more")
            return False
        if problems := in_the_way(base, tip):
            raise Later("In the main checkout stand in the way: " + ", ".join(problems[:5]))
        write_json(HOME / "moving.json", {"base": base, "tip": tip, "entries": entries})
        if main_is_here():
            for _ in range(15):
                moved = try_git("merge", "--ff-only", tip, at=MAIN)
                if moved.returncode == 0 or git("rev-parse", REF, at=COMMON) != base:
                    break
                time.sleep(2)       # such as another git command there
        elif f"branch {REF}" in git("worktree", "list", "--porcelain", at=COMMON).splitlines():
            raise Later(f"{BRANCH} is not checked out in the main checkout, but in another worktree.")
        else:
            moved = try_git("update-ref", REF, tip, base, at=COMMON)
        tidy_up()
        if git("rev-parse", REF, at=COMMON) != tip:
            raise Later(f"git did not move main: {moved.stderr.strip()[:500]}")
        return True


def tidy_up():
    """After main was moved, or after a crash while it was."""
    moving = read_json(HOME / "moving.json")
    if not moving:
        return
    base, tip = moving["base"], moving["tip"]
    for _ in range(30):     # a git command that outlived the queue
        if not (COMMON / "index.lock").exists():
            break
        time.sleep(1)
    if is_in(tip, REF):
        for entry in moving["entries"]:
            record_landing(entry, base)
    elif main_is_here() and git("rev-parse", REF, at=COMMON) == base:
        put_back(base, tip)
    (HOME / "moving.json").unlink()


def put_back(base, tip):
    """If git stopped half way, files of the tip lie in the main checkout. Only these go back: nobody had changed them before."""
    there = set(names("ls-tree", "-r", "--name-only", base, at=COMMON))
    back = []
    for name in names("diff", "--name-only", "--no-renames", base, tip, at=COMMON):
        as_new = is_as_in(tip, name)        # written already, or deleted already
        if as_new and name in there:
            back.append(name)
        elif as_new:
            (MAIN / name).unlink()
    for start in range(0, len(back), 50):
        try_git("checkout", base, "--", *back[start:start + 50], at=MAIN)


def record_landing(entry, base):
    if any(old["branch"] == entry["branch"] and old["tip"] == entry["tip"] for old in landed_before()[:20]):
        return
    commits = raw_git("log", "--reverse", "--format=  %h %s", f"{entry['onto']}..{entry['tip']}", at=COMMON)
    finish(entry, "landed", f"It is on {BRANCH} as:\n{commits}To go on with this branch: {CALL} follow", tip=entry["tip"], log=entry["log"])


# ---------------------------------------------------------------- The queue


def new_log(entry):
    """A file for what the checks say. The oldest go."""
    logs = sorted((HOME / "logs").glob("*.log"), key=lambda file: file.stat().st_mtime)
    for old in logs[:-60]:
        old.unlink(missing_ok=True)
    return HOME / "logs" / f"{time.strftime('%m%d-%H%M%S')}-{entry['branch'].split('/')[-1]}.log"


def land(entries):
    """Brings them onto main together. If that is not good, in two halves, down to the one that is at fault."""
    written = settings_of_main().written
    base = tip = git("rev-parse", REF, at=COMMON)
    ready = []
    at_work(entries)
    step("rebase")
    for entry in entries:
        try:
            with timed(f"rebase {entry['branch']}"):
                new = onto_main(entry, tip, written)
            if new == tip:
                if not ready:
                    finish(entry, "landed", f"Everything in it was on {BRANCH} already.")
                continue
            if problems := in_the_way(tip, new):
                raise Later("In the main checkout stand in the way: " + ", ".join(problems[:5]))
        except Out as problem:
            if why := goes_down():
                hold(entry, why)
                continue
            # With another one below it, it has its own turn in the next round.
            if not ready:
                finish(entry, "failed", str(problem), problem.step, problem.reason)
            continue
        except Later as problem:
            hold(entry, str(problem))
            continue
        ready.append({**entry, "onto": tip, "tip": new})
        tip = new
    if not ready:
        return
    at_work(ready)
    log, plain = new_log(ready[0]), [entry for entry in entries if any(entry["branch"] == each["branch"] for each in ready)]
    for entry in ready:
        entry["log"] = str(log)
    say(f"checks {', '.join(entry['branch'] for entry in ready)} on {base[:10]}")
    try:
        ready[-1]["tip"] = tip = check(tip, base, log)
        step("land")
        move_main(base, tip, ready)
    except Later as problem:
        if len(ready) == 1 or NOW["steps"][-1]["name"] != "land":
            for entry in plain:
                hold(entry, str(problem))
        else:       # a file in the way of one must not hold up the others
            begins_again("A file was in the way, now in parts")
            one_by_one(plain[:1], plain[1:])
    except Out as problem:
        if why := goes_down():
            for entry in plain:
                hold(entry, why)
            return
        if not log.exists() or not log.stat().st_size:      # nothing had run yet
            log.write_text(f"{problem}\n", "utf-8")
        if len(ready) == 1:
            unsure = "" if known_good(git("rev-parse", f"{base}^{{tree}}", at=COMMON)) else \
                f"\nThe {BRANCH} below it was never checked by the queue, so the fault may be there."
            finish(ready[0], "failed", str(problem) + unsure, problem.step, problem.reason, log=str(log))
            return
        say("  not good together: in two halves")
        begins_again(f"Not good together, now {'one by one' if len(plain) == 2 else 'in halves'}")
        one_by_one(plain[:len(plain) // 2], plain[len(plain) // 2:])


def begins_again(why):
    """For whoever looks: the parts start with the first step. It is said until all of them have ended; of a half that is split once more, the first reason stays."""
    with SHOWN:
        NOW.setdefault("split", why)


def one_by_one(*parts):
    for part in parts:
        if part := [entry for entry in part if still_waits(entry)]:
            land(part)


def prepare():
    (HOME / "no-hooks").mkdir(exist_ok=True)
    if not (WORK / ".git").exists():
        with timed("make the worktree of the queue"):
            WORK.parent.mkdir(parents=True, exist_ok=True)
            (HOME / "built.txt").unlink(missing_ok=True)
            git(*carefully(), "worktree", "add", "--force", "--detach", WORK, REF, at=COMMON)
    Path(git("rev-parse", "--absolute-git-dir", at=WORK), "index.lock").unlink(missing_ok=True)
    # This one has no files, only an index, so it is made anew each time.
    if (SKETCH / ".git").exists():
        git("worktree", "remove", "--force", "--force", SKETCH, at=COMMON)
    elif SKETCH.exists():
        shutil.rmtree(SKETCH)
    git(*carefully(), "worktree", "add", "--force", "--no-checkout", "--detach", SKETCH, REF, at=COMMON)
    none = Path(git("rev-parse", "--absolute-git-dir", at=SKETCH), "info/sparse-checkout")
    none.parent.mkdir(exist_ok=True)
    none.write_text("/no-file-at-all\n", "utf-8")
    git(*carefully(), "-c", "core.sparseCheckout=true", "read-tree", "-mu", "HEAD", at=SKETCH)


def run():
    """Works through the queue until nothing waits. A second one ends at once."""
    turn, program = Lock("lock"), Path(__file__).read_bytes()
    if not turn.take():
        return 0
    say("the queue starts")
    NOW["alive"], end = time.time(), threading.Event()
    at_rest()
    threading.Thread(target=give_signs_of_life, args=(end,), daemon=True).start()
    code = 0
    try:
        with Lock("state"):
            tidy_up()
        prepare()
        leave_room(settings_of_main().limit.processor)
        while True:
            due = []
            try:
                with Lock("state"):
                    tidy_up()       # if git could not run in the middle of moving main
                    entries = waiting()
                    if not entries or Path(__file__).read_bytes() != program:
                        # Inside the lock, so whoever hands in now sees that nobody is at work.
                        with SHOWN:
                            end.set()
                            NOW.clear()
                            (HOME / "now.json").unlink(missing_ok=True)
                            with contextlib.suppress(Later):
                                write_status()
                        say("the queue ends")
                        turn.release()
                        break
                due = [entry for entry in entries if entry.get("again", 0) <= time.time()]
                if due:
                    land(due[:settings_of_main().at_once])
                    at_rest()
            except Later as problem:        # not even git can run
                for entry in due:
                    hold(entry, str(problem))
                with contextlib.suppress(Later):
                    at_rest()
                due = []
            if not due:
                time.sleep(2)
    except Exception:
        say(traceback.format_exc())
        for entry in waiting():
            if entry.get("again", 0) <= time.time():
                hold(entry, f"The queue itself failed: {traceback.format_exc().strip().splitlines()[-1][:300]} See {HOME / 'runner.log'}")
        end.set()
        turn.release()
        code = 1
    if code == 0:
        start_queue()       # the newer program, if a landing has changed this one
    return code


def start_queue():
    """In the background, if something is due and nobody is at work. With the program of main, whoever calls."""
    due = [entry for entry in waiting() if entry.get("again", 0) <= time.time()]
    turn = Lock("lock")
    if not due or not turn.take():
        return
    turn.release()
    command = [python(), str(PROGRAM), "run"]
    options = {"cwd": COMMON, "env": clean_environment(), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if not WINDOWS:
        subprocess.Popen(command, start_new_session=True, **options)
    else:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        try:        # so that it outlives the terminal of the worker, where that is allowed
            subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except OSError:
            subprocess.Popen(command, creationflags=flags, **options)
    for _ in range(100):        # until it is at work, or was already done
        time.sleep(0.1)
        if not turn.take():
            return
        turn.release()
        if not waiting():
            return


# ---------------------------------------------------------------- How it looks

WIDE = 80


def obeys():
    """Whether the output is a terminal that follows the usual signs for colors and places. On Windows it is told to."""
    if not sys.stdout.isatty():
        return False
    if WINDOWS:
        output, mode = ctypes.windll.kernel32.GetStdHandle(-11), ctypes.c_uint32()
        return bool(ctypes.windll.kernel32.GetConsoleMode(output, ctypes.byref(mode)) and ctypes.windll.kernel32.SetConsoleMode(output, mode.value | 4))
    return True


LIVE = False        # whether this program shows the live view


def colors():
    """Green, red, yellow and plain, where the terminal shows them."""
    if os.environ.get("NO_COLOR") or not (LIVE or obeys()):
        return [lambda text: text] * 3
    return [lambda text, code=code: f"\033[{code}m{text}\033[0m" for code in (32, 31, 33)]


def fit(text, width):
    """A column: always with a gap to the next one. How many commits there are besides is never cut off."""
    text = text.encode("ascii", "replace").decode()
    if len(text) >= width and (more := re.search(r" \+\d+ more$", text)):
        return fit(text[:more.start()], width - len(more[0])).rstrip() + more[0] + " "
    return (text if len(text) < width else text[:width - 3] + "..").ljust(width)


def short(branch):
    return branch.split("/", 1)[-1]


def ago(when):
    minutes = max(0, int((time.time() - when) / 60))
    return f"{minutes} min ago" if minutes < 100 else f"{minutes // 60} h ago" if minutes < 2880 else f"{minutes // 1440} days ago"


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def stopped_since(status):
    """The last sign of life, if something is to be done and whoever does it gives none any more, else None. A hand-in starts the queue, so it counts
    as one while nothing lands."""
    signs = [status["alive"] or 0, *(each["since"] for each in status["waiting"] if not status["now"])]
    return max(signs) if (status["now"] or status["waiting"]) and time.time() - max(signs) > ALIVE else None


def at_time(when):
    """The time of day, and the day if it is another one."""
    day = time.localtime(when)
    return time.strftime("%H:%M" if day[:3] == time.localtime()[:3] else "%Y-%m-%d %H:%M", day)


def builds():
    """Who builds and who waits to, without the build of a landing, which is shown as a step of it."""
    return [each for each in in_line(tickets(ticket_folder(settings_of_main()))) if each.kind != "landing"]


def a_part(label, entries, stays):
    """Of the picture: entries are lists of lines, and so many of them, the first ones, have to be seen also in a low window."""
    return SimpleNamespace(label=label, entries=entries, stays=stays)


def part_of_builds(building, lack, no_room=None):
    """Apart from the landings: these are workers who build their own unfinished work. Nothing if nobody does."""
    if not building:
        return []
    yellow = colors()[2]
    lines = ["", "BUILDS   Workers building their own unfinished work. These are not landings."]
    if lack and any(each.builds for each in building):
        lines.append(" " * 9 + yellow(f"Slow at the moment: {lack}."))
    entries, lines = [lines], []
    for one in building:
        if one.builds:
            waited = int((one.began - one.asked) / 60) if one.began else 0
            since = "building" + (f" for {clock(time.time() - one.began)}" if one.began else "") + (f", waited {waited} min before" if waited else "")
            entries.append([" " * 9 + yellow("now  ") + fit(name_of_build(one), 25) + since])
    stays = len(entries) + 1
    if no_room and any(not each.builds and not each.main for each in building):
        lines += textwrap.wrap(f"No other one begins now: {no_room}.", WIDE, initial_indent=" " * 9, subsequent_indent=" " * 9)
    for number, one in enumerate((each for each in building if not each.builds), 1):
        small = f", goes first: {settings_of_main().first.why}" if is_first(one) else ", small: may go first" if one.kind == "small" else ""
        entries.append([*lines, " " * 9 + f"{number:<5}" + fit(name_of_build(one), 25) + f"waiting for {clock(time.time() - one.asked)}{small}"])
        lines = []
    return [a_part("BUILDS", entries, stays)]


def name_of_build(one):
    return "main checkout" if one.main else re.split(r"[\\/]", one.root)[-1]


def parts_of_turns(kinds):
    yellow, parts = colors()[2], []
    for name, queue, why in kinds:
        entries, waiting_ = [], 0
        for place, one in enumerate(sorted(queue, key=lambda each: not each.builds)):
            waiting_ += not one.builds
            state = f"running for {clock(time.time() - one.began)}" if one.builds else f"waits for {clock(time.time() - one.asked)}"
            state += f", goes first: {settings_of_main().first.why}" if is_first(one) and not one.builds else ""
            head = yellow("now  ") if one.builds else f"{waiting_:<5}"
            entries.append([""] * (place == 0) + [fit(name.upper() if place == 0 else "", 9) + head + fit(name_of_build(one), 25) + state])
            if waiting_ == 1 and not one.builds and why:
                entries[-1] += textwrap.wrap(why, WIDE, initial_indent=" " * 14, subsequent_indent=" " * 14)
        parts.append(a_part(name.upper(), entries, sum(bool(each.builds) for each in queue) + 1))
    return parts


def how_many(building, kinds):
    """Who is busy besides the landings: builds, and turns of all kinds together."""
    found = []
    for queue, now, waits in ((building, "building", "to build"), ([one for _, queue, _ in kinds for one in queue], "running", "to run")):
        busy = sum(bool(each.builds) for each in queue)
        found += [f"{busy} {now}"] * bool(busy) + [f"{len(queue) - busy} waiting {waits}"] * (len(queue) > busy)
    return ", ".join(found)


def picture(*what):
    """The lines that status prints."""
    return [line for part in parts_of_picture(*what) for entry in part.entries for line in entry]


def parts_of_picture(status, building=(), lack=None, kinds=(), no_room=None):
    """The picture, made from nothing but status.json and the tickets of the builds. The most important parts come first."""
    green, red, yellow = colors()
    left = status["not_uploaded"]
    uploaded = "never uploaded" if left is None else f"{len(left)} not uploaded" if left else "all uploaded"
    now, since = status["now"], stopped_since(status)
    stopped = since is not None
    if stopped:
        during = f", during {now['steps'][-1]['name']}" if now else ""
        lines = [red(f"OUROBOROS IS STOPPED. Start it again: {CALL} start"), f"Since {at_time(since)}{during}. {BRANCH} {status['main']}, {uploaded}"]
    else:
        lines = ["OUROBOROS" + f"{BRANCH} {status['main']}, {uploaded}".rjust(WIDE - 9)]
    if not now and not status["waiting"]:
        rest = how_many(building, kinds) or f"{BRANCH[0].upper() + BRANCH[1:]} is {status['main']}, {uploaded}"
        lines += ["", *textwrap.wrap(f"Nothing to swallow. {rest}.", WIDE)]
    if now:
        lines.append("")
        for number, entry in enumerate(now["branches"]):
            lines.append(yellow(("WAS AT   " if stopped else "NOW      ") if number == 0 else " " * 9) + fit(short(entry["branch"]), 25) + fit(entry["title"], WIDE - 34).rstrip())
        reached, parts = [each["name"] for each in now["steps"]], []
        for name in STEPS:
            if name == reached[-1]:
                tests = f" {now['tests']['done']}/{now['tests']['all']}" if now["tests"] and name == "tests" else ""
                parts.append((name.upper() + tests, yellow))
            else:
                parts.append((name + (" ok" if name in reached else ""), str))
        plain = " > ".join(text for text, _ in parts)
        # A stopped landing does not go on: its clock ends with the last sign of life.
        took = clock(max(0, (since if stopped else time.time()) - now["began"])) + (f" of about {max(1, round(status['usual_seconds'] / 60))} min" if status["usual_seconds"] else "")
        lines.append(" " * 9 + " > ".join(paint(text) for text, paint in parts) + took.rjust(max(len(took) + 1, WIDE - 9 - len(plain))))
        if now.get("short") and not stopped:
            lines += textwrap.wrap(f"waits: {now['short']}", WIDE, initial_indent=" " * 9, subsequent_indent=" " * 9)
    parts = [a_part("", [lines], 1)]
    if status["waiting"]:
        parts.append(a_part("WAITING", [], 1))
        for number, entry in enumerate(status["waiting"], 1):
            lines = [""] * (number == 1)
            parts[-1].entries.append(lines)
            lines.append(("WAITING" if number == 1 else "").ljust(9) + f"{number:<3}" + fit(short(entry["branch"]), 22) + fit(entry["title"], WIDE - 34).rstrip())
            if entry.get("first"):
                lines += textwrap.wrap(f"goes first: {entry['first']}", WIDE, initial_indent=" " * 12, subsequent_indent=" " * 12)
            if entry["held"]:
                again = f"at {time.strftime('%H:%M', time.localtime(entry['again']))}" if entry["again"] > time.time() else "next"
                lines += textwrap.wrap(fit(f"tried again {again}: {entry['held']}", 400).rstrip(), WIDE, initial_indent=" " * 12, subsequent_indent=" " * 12)
    parts += part_of_builds(building, lack, no_room) + parts_of_turns(kinds)
    if status["results"]:
        parts.append(a_part("LATELY", [], 0))
    for number, old in enumerate(status["results"][:8]):
        lines = [""] * (number == 0)
        parts[-1].entries.append(lines)
        good = old["state"] == "landed"
        end = f"{(old['tip'] or old['commit'])[:7]} {old['title']}" if good else f"{old['step']}: {old['reason']}" if old["state"] == "failed" else ""
        state = {"landed": "landed", "failed": "FAILED"}.get(old["state"], "out")
        paint = {"landed": green, "failed": red}.get(old["state"], str)
        lines.append(("LATELY" if number == 0 else "").ljust(9) + paint(state.ljust(8)) + ago(old["ended"]).ljust(13) + fit(short(old["branch"]), 22) + fit(end, WIDE - 52).rstrip())
        if old["state"] == "failed" and old["log"]:
            # Never cut, as somebody has to open it.
            lines.append(" " * 29 + f"log: {old['log']}" if len(old["log"]) <= WIDE - 34 else " " * 9 + old["log"])
    return parts


# ---------------------------------------------------------------- The live view


def in_rows(parts, rows):
    """The lines of the picture that fit into so many rows. What has ended goes first, then the ends of the longest lists; each says how many more
    there are."""
    kept = [len(part.entries) for part in parts]

    def lines_of(part, count):
        shown = [line for entry in part.entries[:count] for line in entry]
        if left := len(part.entries) - count:
            shown += [" " * 9 + f"and {left} more"] if count else ["", part.label.ljust(9) + f"{left}, for which there is no room"]
        return shown

    def lines():
        return [line for part, count in zip(parts, kept) for line in lines_of(part, count)]

    while len(lines()) > rows:
        spare = [(part.stays == 0, count - part.stays, place) for place, (part, count) in enumerate(zip(parts, kept)) if count > part.stays]
        if not spare:
            break
        kept[max(spare)[2]] -= 1
    if len(lines()) > rows and not parts[-1].stays:
        parts, kept = parts[:-1], kept[:-1]
    found = lines()
    return found if len(found) <= rows else [*found[:rows - 1], f"{len(found) - rows + 1} more lines, for which the window is too low"][:rows]


def cut(line, columns):
    """So much of a line as fits into the window, with its colors, and what stood behind it before cleared away."""
    found, used, colored = "", 0, False
    for piece in re.split(r"(\033\[\d+m)", line):
        if re.fullmatch(r"\033\[\d+m", piece):
            found, colored = found + piece, piece != "\033[0m"
            continue
        for sign in piece:
            sign = sign if sign.isprintable() else " "      # what a name brings along must not command the terminal
            wide = 0 if unicodedata.combining(sign) else 2 if unicodedata.east_asian_width(sign) in "WF" else 1
            if used + wide > columns:
                return found + "\033[0m" * colored
            found, used = found + sign, used + wide
    return found + "\033[K" * (used < columns)      # not in a full line: some terminals would take away its last sign


class Screen:
    """The terminal, on its second screen: the first one, and what can be scrolled back to, stay as they are."""

    def __init__(self):
        self.shown, self.drawn, self.whole, self.restore = [], None, 0, []
        self.keys = str     # says what was typed: nothing, if this program does not take the keys
        self.told = self.asked = None       # the size of a terminal of Git Bash, and when it was asked for

    @staticmethod
    def of_git_bash():
        """Its window can be no console of Windows but a pipe with a name of its own, which follows the usual signs."""
        if not WINDOWS or sys.stdout.isatty():
            return False
        import msvcrt
        name = ctypes.create_string_buffer(1024)
        kernel = ctypes.WinDLL("kernel32")
        with contextlib.suppress(OSError, ValueError):
            if kernel.GetFileInformationByHandleEx(ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno())), 2, name, len(name)):     # FileNameInfo
                length = int.from_bytes(name.raw[:4], "little")
                return bool(re.search(r"\\(msys|cygwin)-[0-9a-f]+-pty\d+-to-master", name.raw[4:4 + length].decode("utf-16-le", "replace")))
        return False

    def open(self):
        """False if this is no terminal, or one that cannot draw over what it shows."""
        self.pipe = self.of_git_bash()
        if os.environ.get("TERM") == "dumb" or not (self.pipe or sys.stdout.isatty()):
            return False
        if WINDOWS and not self.pipe:
            kernel, mode = ctypes.windll.kernel32, ctypes.c_uint32()
            output = kernel.GetStdHandle(-11)
            if not kernel.GetConsoleMode(output, ctypes.byref(mode)) or not obeys():
                return False
            self.restore.append(lambda: kernel.SetConsoleMode(output, mode.value))
        self.take_keys()
        self.restore.append(lambda: self.write("\033[0m\033[?25h\033[?1049l"))
        self.write("\033[?1049h\033[?25l")
        return True

    def take_keys(self):
        """From here on Ctrl+C is a key like all others, which only this program gets: else whoever has started it, such as make, ends too, and says
        something or even asks. What is typed does not stand in the picture. Where that is not possible, Ctrl+C ends it as usual."""
        if self.pipe or not sys.stdin.isatty():     # a pipe of Git Bash: taking the keys there blocks its window
            return
        if WINDOWS:
            import msvcrt
            kernel, mode = ctypes.windll.kernel32, ctypes.c_uint32()
            typed = kernel.GetStdHandle(-10)
            if kernel.GetConsoleMode(typed, ctypes.byref(mode)) and kernel.SetConsoleMode(typed, mode.value & ~1):      # ENABLE_PROCESSED_INPUT
                self.restore.append(lambda: kernel.SetConsoleMode(typed, mode.value))
                self.keys = lambda: "".join(iter(lambda: msvcrt.getwch() if msvcrt.kbhit() else "", ""))
            return
        import select
        import termios
        before, typed = termios.tcgetattr(sys.stdin), sys.stdin.fileno()
        termios.tcsetattr(typed, termios.TCSANOW, [*before[:3], before[3] & ~(termios.ECHO | termios.ICANON | termios.ISIG), *before[4:]])
        self.restore.append(lambda: termios.tcsetattr(typed, termios.TCSAFLUSH, before))

        def keys():
            if not select.select([typed], [], [], 0)[0]:
                return ""
            return os.read(typed, 1024).decode(errors="replace") or "\x03"      # nothing: the window is gone
        self.keys = keys

    def rest(self, seconds):
        """Waits, but not longer than until Ctrl+C."""
        if "\x03" in self.keys():
            raise KeyboardInterrupt
        time.sleep(seconds)

    def close(self):
        while self.restore:
            with contextlib.suppress(OSError, ValueError):      # the window may be gone
                self.restore.pop()()

    @staticmethod
    def write(text):
        sys.stdout.write(text)
        sys.stdout.flush()

    def size(self):
        """Columns and rows."""
        if not self.pipe:
            with contextlib.suppress(OSError):
                if all(found := tuple(os.get_terminal_size(sys.stdout.fileno()))):
                    return found
            return 80, 24
        if not self.asked or time.monotonic() - self.asked > 5:        # it takes a program to ask
            self.asked = time.monotonic()
            with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
                rows, columns = map(int, subprocess.run(["stty", "size"], stdin=sys.stdin, capture_output=True, text=True, timeout=5).stdout.split())
                self.told = (columns, rows) if columns and rows else None
        return self.told or (80, 24)

    def draw(self, lines, size):
        """Only what has changed, and now and then all of it, in case something else has written into the window."""
        columns, rows = size
        text = "" if size == self.drawn else "\033[0m\033[2J"
        if text:
            self.shown = []
        whole = bool(text) or time.monotonic() - self.whole > 10
        lines = [cut(line, columns) for line in lines[:rows]]
        lines += ["\033[K"] * (len(self.shown) - len(lines))
        for row, line in enumerate(lines):
            if whole or row >= len(self.shown) or self.shown[row] != line:
                text += f"\033[{row + 1};1H{line}"
        if text:
            self.write(text)
        self.shown, self.drawn, self.whole = lines, size, time.monotonic() if whole else self.whole


def stamp(file):
    """Changes whenever the file does."""
    with contextlib.suppress(OSError):
        found = file.stat()
        return found.st_mtime_ns, found.st_size
    return None


class Look:
    """What the live view shows. It only reads, and asks git only when main has moved or was uploaded, which the files of git tell."""

    def __init__(self):
        self.status = self.file = self.refs = self.git = self.what = None
        self.times = self.parts = ()

    def again(self):
        refs = [stamp(COMMON / name) for name in (REF, f"refs/remotes/origin/{BRANCH}", "packed-refs", "reftable/tables.list")]
        if refs != self.refs:
            KEPT.clear()
            KEPT["settings"] = settings_of_main()
            self.git, self.refs = main_and_uploads(), refs
        file = stamp(HOME / "status.json")
        if file != self.file or not self.status:
            if found := read_json(HOME / "status.json"):
                self.status, self.file = found, file
            elif not self.status:       # nothing was ever handed in here
                self.status = how_it_stands(settings_of_main())
        building = builds()
        self.what = ({**self.status, **self.git}, building, shortage(self.busy) if building else None, turns_as_written(),
                     lack_of_memory(settings_of_main()) if building else None)

    def busy(self):
        """Of the last seconds, without waiting for it."""
        if not WINDOWS:
            return processor()
        before = self.times[0] if self.times else None
        self.times = [*self.times[-4:], processor_times()]
        return busy_since(before) if before else 0


def watch():
    """status, kept open. Without a terminal that can be drawn on it is the usual one, so that no program hangs in it."""
    global LIVE, WIDE
    screen, look, usual = Screen(), Look(), WIDE
    try:
        for name in {"SIGTERM", "SIGHUP", "SIGBREAK"} & set(dir(signal)):       # so that the terminal is put right then too
            signal.signal(getattr(signal, name), lambda *_: sys.exit(1))
        if screen.open():
            LIVE = True
            while True:
                next_one, trouble = time.monotonic() + EVERY, None
                try:
                    look.again()
                except Exception as problem:        # whatever it is, it may be over in a second
                    trouble = what_is_wrong(problem)
                while True:
                    size = screen.size()
                    WIDE = max(60, min(110, size[0]))
                    screen.draw(live_picture(look, trouble, size[1]), size)
                    while (left := next_one - time.monotonic()) > 0 and screen.size() == size:
                        screen.rest(min(left, 0.1))
                    if left <= 0:
                        break
    except KeyboardInterrupt:
        return 0
    except OSError:         # the window is gone
        return 1
    finally:
        before = signal.signal(signal.SIGINT, signal.SIG_IGN)       # a second Ctrl+C must not come between
        screen.close()
        signal.signal(signal.SIGINT, before)
        LIVE, WIDE = False, usual
        KEPT.clear()
    return show(False)


EVERY = 1       # second


def what_is_wrong(problem):
    return f"The picture is old: {type(problem).__name__}: {problem}"


def live_picture(look, trouble, rows):
    try:
        look.parts = parts_of_picture(*look.what) if look.what else []
    except Exception as problem:        # the last one stays
        trouble = trouble or what_is_wrong(problem)
    lines = [colors()[1](trouble)] if trouble else []
    lines += in_rows(look.parts, rows - len(lines)) if look.parts and rows > len(lines) else []
    return lines + ["", "Live. Ctrl+C ends it."] if len(lines) + 2 <= rows else lines


# ---------------------------------------------------------------- Commands


def this_branch(given):
    branch = given or try_git("symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    if not branch:
        sys.exit("No branch is checked out here: name one.")
    return branch


def guess_title(commit):
    """The first commit that does more than docs, tests and generated files, and how many there are besides."""
    main = git("rev-parse", REF, at=COMMON)
    commits = git("rev-list", "--reverse", "--no-merges", f"{start_of(commit, main)}..{commit}", "--not", main, at=COMMON).splitlines()
    settings = settings_of_main()
    beside = fits([*settings.no_title, *settings.no_build, *settings.written])
    says = [each for each in commits if any(not beside(name) for name in names("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", each, at=COMMON))]
    title = git("log", "-1", "--format=%s", (says or commits or [commit])[0], at=COMMON)
    return title + (f" +{len(commits) - 1} more" if len(commits) > 1 else "")


def hand_in(branch, then_wait, title=None):
    if branch == BRANCH or try_git("rev-parse", "-q", "--verify", f"refs/heads/{branch}").returncode:
        sys.exit(f"{branch} is no branch that can be handed in.")
    if not try_git("cat-file", "-e", f"{REF}:{FILE}").returncode == 0 and try_git("cat-file", "-e", f"refs/heads/{branch}:{FILE}").returncode:
        sys.exit(f"Neither {BRANCH} nor {branch} has a settings file. To write one: {CALL} init")
    commit, folder = git("rev-parse", f"refs/heads/{branch}"), None
    for block in git("worktree", "list", "--porcelain").split("\n\n"):
        if f"branch refs/heads/{branch}" in block.splitlines():
            folder = block.splitlines()[0].removeprefix("worktree ")
    if folder and (changed := git("--no-optional-locks", "status", "--porcelain", at=folder)):
        if any(not line.startswith("??") for line in changed.splitlines()):
            sys.exit(f"Not handed in: there are changes in {folder} that are not committed.\n{changed[:1000]}")
        print(f"These files are not in git and do not land:\n{changed[:1000]}")
    with Lock("state"):
        old = read_json(waiting_file(branch))
        # A title that was given stays if the branch is handed in once more before it lands.
        title = " ".join((title or "").split()) or (old or {}).get("given")
        write_json(waiting_file(branch), {"branch": branch, "title": title or guess_title(commit), "given": title, "worker": Path(folder).name if folder else None,
                                          "commit": commit, "at": old["at"] if old else time.time()})
        before = [entry["branch"] for entry in waiting()].index(branch)
        write_status()
    start_queue()
    print(f"Handed in to Ouroboros, the landing queue: {branch} at {git('log', '-1', '--format=%h %s', commit)}\n"
          f"It is shown as: {read_title(branch) or title}\n{before} before it. You are free to go on. How it ends: {CALL} wait {branch}")
    return wait(branch) if then_wait else 0


def read_title(branch):
    return (read_json(waiting_file(branch)) or {}).get("title")


def wait(branch):
    told = None
    while waiting_file(branch).exists():
        entry = read_json(waiting_file(branch))
        if entry and entry.get("held") and entry["held"] != told:
            told = entry["held"]
            print(f"It waits, and is tried again by itself: {told}", flush=True)
        start_queue()
        time.sleep(1)
    result = next((old for old in history() if old["branch"] == branch), None)
    if not result:
        print(f"{branch} was never handed in.")
        return 1
    print(f"{branch}: {result['state']}{' at ' + result['step'] if result['step'] else ''}. {result['text']}")
    return 0 if result["state"] == "landed" else 1


def take_out(branch):
    with Lock("state"):
        entry = read_json(waiting_file(branch))
        if not entry:
            print(f"{branch} does not wait.")
            return 1
        finish(entry, "taken out", "By hand.")
    print(f"{branch} is out of the queue.")
    return 0


def follow():
    head = git("rev-parse", "HEAD")
    done = next((old for old in landed_before() if is_in(old["commit"], head) and not is_in(old["tip"], head)), None)
    arguments = ["--onto", BRANCH, done["commit"]] if done else [BRANCH]
    print(f"git rebase {' '.join(arguments)}", flush=True)
    return subprocess.run(["git", "rebase", *arguments]).returncode


def show(as_json):
    write_status()      # main may have moved or been uploaded since
    status = read_json(HOME / "status.json")
    building = [] if as_json else builds()
    print(json.dumps(status, indent=1) if as_json else "\n".join(picture(status, building, shortage() if building else None, turns(), lack_of_memory(settings_of_main()) if building else None)))
    return 0


def not_uploaded():
    left = try_git("log", "--reverse", "--format=%H %h %s", f"refs/remotes/origin/{BRANCH}..{REF}")
    if left.returncode:
        sys.exit("Nothing was ever uploaded from here.")
    ends = {old["tip"]: old["branch"] for old in landed_before()}
    lines = left.stdout.splitlines()
    for line in lines:
        full, rest = line.split(" ", 1)
        print(rest + (f"   [{ends[full]}]" if full in ends else ""))
    print(f"{len(lines)} commits on {BRANCH} are not uploaded.")
    return 0


def start():
    for entry in waiting():
        if entry.get("again"):
            write_json(waiting_file(entry["branch"]), {**entry, "again": 0})
    start_queue()
    return show(False)


def init():
    file = checkout_here() / FILE
    if file.exists():
        sys.exit(f"{file} is there already.")
    file.write_text(START_OF_SETTINGS.format(main=BRANCH), "utf-8", newline="\n")
    print(f"Written: {file}\nSay in it how to build and test, commit it, and hand the branch in: {CALL} hand-in")
    return 0


def show_settings(file):
    found = understand(Path(file).read_text("utf-8-sig"), file) if file else settings_here()

    def plain(value):
        if isinstance(value, SimpleNamespace):
            return {name: plain(each) for name, each in vars(value).items() if each not in (None, [], {}) and name not in ("written", "said")}
        if isinstance(value, dict):
            return {name: plain(each) for name, each in value.items()}
        return [plain(each) for each in value] if isinstance(value, list) else getattr(value, "pattern", value)
    print(json.dumps({**plain(found), "main": found.main or BRANCH}, indent=1))
    print(f"{file or FILE} is right. Above is what it says, with the usual value for all that is not in it.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["hand-in", "status", "take-out", "wait", "follow", "not-uploaded", "start", "run", "build", "turn", "limit", "init", "settings"])
    parser.add_argument("branch", nargs="?")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--watch", action="store_true", help="for status: keep it open and up to date, until Ctrl+C")
    parser.add_argument("--title", help="for hand-in: one plain sentence about what it brings")
    parser.add_argument("--small", action="store_true", help="for build: only a few files, so it may go before big ones")
    parser.add_argument("--for", dest="asker", type=int, metavar="PID", help="for limit: which program. For build and turn: the program that asks. Nobody waits for a turn any more once it has ended")
    parser.add_argument("--hold", action="store_true", help="for turn: in place of a command. It says TURN, and the turn lasts until its input ends, or the process whose id is written to it")
    parser.add_argument("--as", dest="who", help="for turn: who it is for, if not this checkout. Each has one turn at a time")
    parser.add_argument("--card-gb", type=float, help="for turn: how much memory of the graphics card it needs")
    parser.add_argument("--minutes", type=float, help="for turn: the longest it may take. Whoever names few may go before others while a measurement waits")
    parser.add_argument("--alone", action="store_true", help="for turn: a measurement. It waits until nothing else has a turn of this name, and nobody gets one until it is done")
    parser.add_argument("--version", action="version", version=VERSION)
    said = sys.argv[1:]
    cut = said.index("--") if "--" in said else len(said)
    chosen, words = parser.parse_args(said[:cut]), said[cut + 1:]
    if sys.stdout is None:      # pythonw.exe, as at the logon
        sys.stdout = sys.stderr = open(os.devnull, "w")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    find_places(anywhere=chosen.command in ("turn", "limit"))
    try:
        if chosen.command == "hand-in":
            return hand_in(this_branch(chosen.branch), chosen.wait, chosen.title)
        if chosen.command in ("wait", "take-out"):
            return {"wait": wait, "take-out": take_out}[chosen.command](this_branch(chosen.branch))
        if chosen.command == "status":
            if chosen.watch and chosen.json:
                sys.exit("Either --watch or --json.")
            return watch() if chosen.watch else show(chosen.json)
        if chosen.command == "settings":
            return show_settings(chosen.branch)
        if chosen.command == "build":
            return build(chosen.small, chosen.asker, words)
        if chosen.command == "limit":
            return leave_room(settings_here().limit.processor, chosen.asker or sys.exit("limit needs --for and a process id."))
        if chosen.command == "turn":
            return turn(chosen.branch or "", words, chosen.hold, chosen.asker, chosen.who, chosen.card_gb, chosen.minutes, chosen.alone)
        return {"follow": follow, "not-uploaded": not_uploaded, "start": start, "run": run, "init": init}[chosen.command]()
    except (Wrong, Later) as problem:
        sys.exit(str(problem))


if __name__ == "__main__":
    sys.exit(main())
