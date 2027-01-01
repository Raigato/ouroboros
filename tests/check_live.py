"""Checks the live view of the queue (ouroboros.py status --watch) in a terminal that is not on the screen, with a small project and a line of its own.

    python tests/check_live.py [words]     only the cases whose names have one of the words
    python tests/check_live.py --look [columns] [rows] [seconds]     no test: prints what the live view of this project shows, and what it costs

No window. About 20 seconds. Ends with 1 if something is wrong.
"""
import concurrent.futures
import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = next(file for file in (ROOT / "ouroboros.py", ROOT / "scripts/ouroboros.py") if file.exists())
sys.path.insert(0, str(PROGRAM.parent))
sys.dont_write_bytecode = True
import ouroboros as queue  # noqa: E402

WINDOWS = os.name == "nt"
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
CLEAN = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "OUROBOROS_")) and name not in ("NO_COLOR", "TERM")} | {"PYTHONDONTWRITEBYTECODE": "1"}


# ---------------------------------------------------------------- A terminal without a window

class Picture:
    """What a terminal would show of what a program writes: only the signs that are needed here."""

    def __init__(self, columns, rows):
        self.columns, self.rows, self.second, self.cursor, self.scrolled, self.left, self.bells = columns, rows, False, True, 0, "", 0
        self.pages, self.row, self.column = {False: self.empty(), True: self.empty()}, 0, 0

    def empty(self):
        return [[" "] * self.columns for _ in range(self.rows)]

    def resize(self, columns, rows):
        self.columns, self.rows = columns, rows
        for name, page in self.pages.items():
            self.pages[name] = [(row + [" "] * columns)[:columns] for row in (page + self.empty())[:rows]]

    def text(self, second=None):
        return "\n".join("".join(row).rstrip() for row in self.pages[self.second if second is None else second]).rstrip()

    def down(self):
        if self.row == self.rows - 1:
            self.scrolled += 1
            self.pages[self.second] = self.pages[self.second][1:] + [[" "] * self.columns]
        else:
            self.row += 1

    def take(self, text):
        text = self.left + text
        self.left = ""
        for sign in re.finditer(r"\x1b\[([?>=]?)([\d;]*)([ -/]*[@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78cM]|(\x1b.*)|([\x00-\x1f])|([^\x00-\x1f\x1b]+)", text, re.DOTALL):
            special, numbers, order, rest, control, plain = sign.groups()
            page = self.pages[self.second]
            if rest:
                self.left = rest
            elif plain:
                for each in plain:
                    if self.column >= self.columns:
                        self.column = 0
                        self.down()
                    self.pages[self.second][self.row][self.column] = each
                    self.column += 1
            elif control:
                if control == "\n":
                    self.down()
                elif control == "\r":
                    self.column = 0
                elif control == "\b":
                    self.column = max(0, self.column - 1)
            elif order:
                many = [int(each or 0) for each in numbers.split(";")]
                step = max(1, many[0])
                if special == "?" and order in "hl":
                    if 25 in many:
                        self.cursor = order == "h"
                    if 1049 in many:
                        self.second = order == "h"
                        if self.second:
                            self.pages[True] = self.empty()
                elif order in "Hf":
                    self.row, self.column = min(self.rows, step) - 1, min(self.columns, max(1, many[1]) if len(many) > 1 else 1) - 1
                elif order == "K":
                    start, end = {0: (self.column, self.columns), 1: (0, self.column + 1), 2: (0, self.columns)}[many[0]]
                    page[self.row][start:end] = [" "] * (min(end, self.columns) - min(start, self.columns))
                elif order == "J":
                    if many[0] == 2:
                        self.pages[self.second] = self.empty()
                    elif many[0] == 0:
                        page[self.row][self.column:] = [" "] * (self.columns - self.column)
                        page[self.row + 1:] = self.empty()[self.row + 1:]
                elif order == "X":
                    page[self.row][self.column:self.column + step] = [" "] * min(step, self.columns - self.column)
                elif order in "ABCDG":
                    self.row = max(0, min(self.rows - 1, self.row + {"A": -step, "B": step}.get(order, 0)))
                    self.column = step - 1 if order == "G" else max(0, min(self.columns - 1, self.column + {"C": step, "D": -step}.get(order, 0)))


class Terminal:
    """Runs a program in it. On Windows a console without a window, elsewhere a pseudo terminal."""

    def __init__(self, command, folder, environment, columns=100, rows=40):
        self.picture, self.said, self.answered, self.lock = Picture(columns, rows), "", 0, threading.RLock()
        (self.begin_on_windows if WINDOWS else self.begin_elsewhere)([str(each) for each in command], str(folder), environment, columns, rows)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def begin_on_windows(self, command, folder, environment, columns, rows):
        from ctypes import wintypes
        kernel = self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.SetConsoleCtrlHandler(None, False)       # else the program could inherit that Ctrl+C does not count
        handle, pointer = ctypes.c_void_p, ctypes.c_void_p
        ends = [handle() for _ in range(4)]
        kernel.CreatePipe(ctypes.byref(ends[0]), ctypes.byref(ends[1]), None, 0)
        kernel.CreatePipe(ctypes.byref(ends[2]), ctypes.byref(ends[3]), None, 0)
        self.console = handle()
        kernel.CreatePseudoConsole.argtypes = [wintypes.DWORD, handle, handle, wintypes.DWORD, pointer]
        assert kernel.CreatePseudoConsole(rows << 16 | columns, ends[0], ends[3], 0, ctypes.byref(self.console)) == 0
        self.input, self.output = ends[1], ends[2]
        size = ctypes.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        kernel.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size))
        kernel.UpdateProcThreadAttribute.argtypes = [pointer, wintypes.DWORD, ctypes.c_size_t, handle, ctypes.c_size_t, pointer, pointer]
        assert kernel.UpdateProcThreadAttribute(attributes, 0, 0x20016, self.console, ctypes.sizeof(handle), None, None)
        start = (ctypes.c_uint64 * 14)()        # STARTUPINFOEXW: its size, at byte 60 dwFlags, at 104 the attributes
        ctypes.cast(start, ctypes.POINTER(ctypes.c_uint32))[0] = 112
        ctypes.cast(start, ctypes.POINTER(ctypes.c_uint32))[15] = 0x100      # none of the handles of this program
        start[13] = ctypes.addressof(attributes)
        there = (ctypes.c_uint64 * 3)()
        block = ctypes.create_unicode_buffer("".join(f"{name}={value}\0" for name, value in sorted(environment.items(), key=lambda each: each[0].upper())) + "\0")
        assert kernel.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, False, 0x80400, block, folder, start, there), ctypes.WinError(ctypes.get_last_error())
        self.process, self.number = handle(there[0]), there[2] & 0xFFFFFFFF
        kernel.CloseHandle(handle(there[1]))
        kernel.CloseHandle(ends[0])
        kernel.CloseHandle(ends[3])

    def begin_elsewhere(self, command, folder, environment, columns, rows):
        import pty
        self.master, inner = pty.openpty()
        self.resize(columns, rows)
        self.process = subprocess.Popen(command, cwd=folder, env={"TERM": "xterm-256color", **environment}, stdin=inner, stdout=inner, stderr=inner, start_new_session=True,
                                        preexec_fn=lambda: __import__("fcntl").ioctl(0, __import__("termios").TIOCSCTTY, 0))
        self.number = self.process.pid
        os.close(inner)

    def read(self):
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            if WINDOWS:
                data, count = ctypes.create_string_buffer(65536), ctypes.c_uint32()
                if not self.kernel.ReadFile(self.output, data, 65536, ctypes.byref(count), None) or not count.value:
                    return
                data = data.raw[:count.value]
            else:
                try:
                    data = os.read(self.master, 65536)
                except OSError:
                    return
                if not data:
                    return
            with self.lock:
                text = decoder.decode(data)
                self.said += text
                self.picture.take(text)
                if self.said.count("\x1b[c") > self.answered:       # the console asks what kind of terminal this is, and waits for it
                    self.answered += 1
                    self.type("\x1b[?61c")

    def type(self, text):
        if WINDOWS:
            self.kernel.WriteFile(self.input, text.encode(), len(text), ctypes.byref(ctypes.c_uint32()), None)
        else:
            os.write(self.master, text.encode())

    def resize(self, columns, rows):
        with self.lock:
            self.picture.resize(columns, rows)
            if WINDOWS:
                self.kernel.ResizePseudoConsole(self.console, ctypes.c_uint32(rows << 16 | columns))
            else:
                import fcntl
                import struct
                import termios
                fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def text(self):
        with self.lock:
            return self.picture.text()

    def until(self, what, seconds=20):
        end = time.time() + seconds
        while not (what(self.text()) if callable(what) else what in self.text()):
            assert time.time() < end, f"waited in vain for {what}. The terminal shows:\n{self.text()}\n{self.said[-1500:]!r}"
            time.sleep(0.02)
        return self.text()

    def code(self, seconds=10):
        """How it ended, or None if it still runs."""
        if WINDOWS:
            code = ctypes.c_uint32()
            if self.kernel.WaitForSingleObject(self.process, int(seconds * 1000)):
                return None
            self.kernel.GetExitCodeProcess(self.process, ctypes.byref(code))
            return code.value
        with contextlib.suppress(subprocess.TimeoutExpired):
            return self.process.wait(seconds)
        return None

    def cost(self):
        """Seconds of the processor, without what it starts."""
        times = [ctypes.c_uint64() for _ in range(4)]
        self.kernel.GetProcessTimes(self.process, *map(ctypes.byref, times))
        return (times[2].value + times[3].value) / 1e7

    def close(self):
        if self.code(0) is None:
            if WINDOWS:
                self.kernel.TerminateProcess(self.process, 1)
            else:
                self.process.kill()
        if WINDOWS:
            time.sleep(0.2)
            self.kernel.ClosePseudoConsole(self.console)
        self.reader.join(5)


# ---------------------------------------------------------------- A project of its own

class Project:
    def __init__(self, folder):
        self.main, self.cache = folder / "project", folder / "local"
        self.home, self.line = self.main / ".git/ouroboros", self.cache / "ouroboros/builds"
        self.environment = CLEAN | {"LOCALAPPDATA": str(self.cache), "XDG_CACHE_HOME": str(self.cache)}
        (self.main / "tools").mkdir(parents=True)
        self.program = self.main / "tools/ouroboros.py"
        self.program.write_bytes(PROGRAM.read_bytes())
        (self.main / "ouroboros.toml").write_text("main = 'main'\n[turns.film]\nat_most = 1\nbig_gb = 6\n")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.commit("Start")
        self.home.mkdir()
        self.held = []

    def git(self, *arguments):
        return subprocess.run(["git", *arguments], cwd=self.main, env=self.environment, capture_output=True, encoding="utf-8", check=True, **QUIET).stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def write(self, name="status.json", **what):
        """As the queue does it: in one step."""
        now = time.time()
        found = {"written": now, "alive": now, "now": None, "waiting": [], "results": [], "usual_seconds": 180, "main": "0000000", "not_uploaded": []} | what
        (self.home / "new").write_text(json.dumps(found), "utf-8")
        for _ in range(200):
            with contextlib.suppress(PermissionError):
                return os.replace(self.home / "new", self.home / name)
            time.sleep(0.01)
        raise AssertionError("status.json is held for seconds")

    def lands(self, *names, since=5):
        return {"branches": [branch(name) for name in names], "began": time.time() - since, "steps": [{"name": "rebase", "began": 0, "ended": 1}], "tests": None, "short": None}

    def ticket(self, name, rest, marks="", folder="", asked=0):
        """Of a program that runs: this one."""
        place = self.line / folder
        place.mkdir(parents=True, exist_ok=True)
        number = (time.time_ns() - int(asked * 10 ** 9)) // 100 + queue.EPOCH + len(self.held)
        file = place / f"{number:019}-{os.getpid()}"
        file.write_text(f"/some/{name}|False|12:00{marks}|{rest}")
        self.held.append(file)
        return file

    def watch(self, columns=100, rows=40, *more, program=None):
        return contextlib.closing(Terminal([sys.executable, program or self.program, "status", "--watch", *more], self.main, self.environment, columns, rows))

    def status(self, *more):
        return subprocess.run([sys.executable, str(self.program), "status", *more], cwd=self.main, env=self.environment, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", timeout=30, **QUIET)


def branch(name, **more):
    return {"branch": name, "title": f"What {name} brings", "worker": name, "commit": "1234567890", "since": time.time(), "held": None, "again": None, "first": None} | more


def ended(name, state="landed"):
    return {"branch": name, "title": f"What {name} brought", "worker": name, "state": state, "commit": "1234567890", "tip": "abcdef1234", "step": "tests", "reason": "2 of 9 failed",
            "log": None, "ended": time.time() - 600, "seconds": 100}


# ---------------------------------------------------------------- The cases

def without_a_terminal_it_is_the_usual_one(p):
    p.write(waiting=[branch("one")])
    asked = time.time()
    live, usual = p.status("--watch"), p.status()
    assert live.returncode == 0 and time.time() - asked < 15 and "\x1b" not in live.stdout, live
    assert live.stdout.splitlines() == usual.stdout.splitlines() and "OUROBOROS" in live.stdout, live.stdout + usual.stdout
    both = p.status("--watch", "--json")
    assert both.returncode == 1 and "Either" in both.stderr, both


def opens_renews_itself_and_ends_quietly(p):
    p.write()
    with p.watch() as terminal:
        terminal.until("Nothing to swallow")
        assert terminal.picture.second and not terminal.picture.cursor, "it is not on the second screen, or the cursor is seen"
        p.write(now=p.lands("first"), waiting=[branch("second", first="the queue itself"), branch("third")], results=[ended("old")])
        text = terminal.until("REBASE")
        assert re.search(r"NOW +first +What first brings", text) and re.search(r"WAITING +1 +second", text) and "goes first: the queue itself" in text and re.search(r"LATELY +landed", text), text
        seen = set()
        end = time.time() + 4
        while time.time() < end:
            seen.add(re.search(r"(\d+:\d\d) of about 3 min", terminal.text())[1])
            time.sleep(0.05)
        assert 4 <= len(seen) <= 6, f"The time has to count on every second: {seen}"
        p.write(results=[ended("first"), ended("old")])
        terminal.until(lambda text: "Nothing to swallow" in text and "WAITING" not in text and "NOW" not in text)
        assert terminal.picture.scrolled == 0, "it scrolled"
        asked = time.time()
        terminal.type("\x03")
        assert terminal.code() == 0 and time.time() - asked < 2, f"code {terminal.code()} after {time.time() - asked:.1f} s"
        time.sleep(0.3)
        assert terminal.picture.cursor and not terminal.picture.second and terminal.text() == "", f"the terminal is not as before: {terminal.text()!r}"


def ctrl_c_ends_nobody_else(p):
    """Such as make, which has started it: it would end with an error, or ask."""
    p.write()
    caller = p.main / "caller.py"
    caller.write_text(f"import subprocess, sys\nprint('ENDED WITH', subprocess.run([sys.executable, {str(p.program)!r}, 'status', '--watch']).returncode, flush=True)\nsys.exit(7)\n")
    with contextlib.closing(Terminal([sys.executable, caller], p.main, p.environment)) as terminal:
        terminal.until("Ctrl+C")
        terminal.type("abc")
        terminal.type("\x03")
        assert terminal.code() == 7, terminal.text()
        assert terminal.until("ENDED") == "ENDED WITH 0"


def draws_only_what_has_changed(p):
    p.write(waiting=[branch(f"b{number}") for number in range(20)], alive=time.time() + 1000)
    with p.watch() as terminal:
        terminal.until("Ctrl+C")
        time.sleep(1.5)
        before = len(terminal.said)
        time.sleep(4)
        more = terminal.said[before:]
        assert "\x1b[2J" not in more and len(more) < 200, f"nothing has changed, and it wrote {len(more)} signs: {more[:300]!r}"


def shows_builds_turns_and_why_the_first_one_waits(p):
    p.write()
    runs = p.ticket("runs", f"8|{int(time.time()) - 65}", ";minutes=30", "turns/film", asked=100)
    waits = p.ticket("waits", "8", ";minutes=30", "turns/film", asked=50)
    p.ticket("measures", "0", ";minutes=5;alone", "turns/film", asked=30)
    p.ticket("kept free by measures", "0", ";alone;kept", "turns/film", asked=30)
    p.ticket("builder", f"big|{int(time.time()) - 5}", asked=70)
    (p.line / "turns/film/start").mkdir()
    (p.line / "turns/film/start/why").write_text(json.dumps({"ticket": waits.name, "why": "the card is full; small ones may pass it until 12:34"}))
    with p.watch() as terminal:
        text = terminal.until("FILM")
        assert re.search(r"BUILDS.*\n(?: +Slow.*\n)? +now +builder +building for 0:\d\d", text), text
        assert re.search(r"FILM +now +runs +running for 1:\d\d\n +1 +waits +waits for 0:5\d\n +the card is full; small ones may pass it until 12:34\n +2 +measures", text) and "kept free" not in text, text
        runs.unlink()
        waits.unlink()
        terminal.until(lambda text: "running for" not in text and re.search(r"FILM +1 +measures", text))


def main_that_moves_or_is_uploaded_shows_at_once(p):
    p.write()
    with p.watch() as terminal:
        terminal.until("never uploaded")
        p.commit("More")
        terminal.until(f"main {p.git('rev-parse', '--short', 'main')}")
        p.git("update-ref", "refs/remotes/origin/main", "main")
        terminal.until("all uploaded")
        p.commit("Still more")
        terminal.until("1 not uploaded")


def goes_on_whatever_happens_to_the_files(p):
    with p.watch() as terminal:
        terminal.until("Nothing to swallow")        # nothing was ever handed in
        p.write(waiting=[branch("one")])
        terminal.until("one")
        (p.home / "status.json").write_text('{"written": 1, "now"')
        time.sleep(1.5)
        assert "What one brings" in terminal.text(), terminal.text()
        (p.home / "status.json").write_text('{"written": 1}')
        terminal.until("The picture is old")
        (p.home / "status.json").unlink()
        p.write(waiting=[branch("two")])
        assert "The picture is old" not in terminal.until("What two brings")
        p.write(waiting=[branch("two", since=1)], alive=1)
        terminal.until("OUROBOROS IS STOPPED")
        assert terminal.code(0) is None


def a_stopped_landing_says_since_when_and_its_clock_stands_still(p):
    alive = time.time() - 1020
    cut = {"branches": [branch("one")], "began": alive - 58, "tests": None, "short": None,
           "steps": [{"name": "rebase", "began": alive - 58, "ended": alive - 55}, {"name": "build", "began": alive - 55, "ended": None}]}
    when = queue.at_time(alive)     # with the day, shortly after midnight
    with p.watch() as terminal:
        p.write(now=cut, alive=alive)
        said = terminal.until("OUROBOROS IS STOPPED")
        assert f"Since {when}, during build." in said and "0:58 of about 3 min" in said, said
        time.sleep(2)
        assert "0:58 of about 3 min" in terminal.text(), terminal.text()
        p.write(waiting=[branch("one", since=alive)], alive=None)
        assert f"Since {when}. main" in terminal.until(f"Since {when}. ")
    assert queue.at_time(1).startswith("19"), "another day is named"


def a_queue_that_is_about_to_start_is_not_stopped(p):
    with p.watch() as terminal:
        p.write(waiting=[branch("one")], alive=None)
        assert "STOPPED" not in terminal.until("What one brings")
        p.write(waiting=[branch("one", since=time.time() - 18)], alive=None)
        time.sleep(1)
        assert "STOPPED" not in terminal.text(), terminal.text()
        terminal.until("OUROBOROS IS STOPPED", 5)       # nobody has started it


def nothing_is_left_out_before_the_first_step(p):
    """A landing is written down in two steps: whose it is, then what is done."""
    commit, now = p.git("rev-parse", "HEAD"), time.time()
    (p.home / "waiting").mkdir()
    for name in ("one", "two"):
        (p.home / f"waiting/{name}.json").write_text(json.dumps({**branch(name), "commit": commit, "at": now}), "utf-8")
    begun = {"alive": now, "branches": [{**branch("one"), "commit": commit}]}
    shown = []
    for more in ({}, {"began": now, "steps": [{"name": "rebase", "began": now, "ended": None}]}):
        (p.home / "now.json").write_text(json.dumps(begun | more), "utf-8")
        said = json.loads(p.status("--json").stdout)
        shown.append(([each["branch"] for each in (said["now"] or {"branches": []})["branches"]], sorted(each["branch"] for each in said["waiting"])))
    assert shown == [([], ["one", "two"]), (["one"], ["two"])], shown


def follows_the_size_of_the_window(p):
    p.write(now=p.lands("lands"), waiting=[branch(f"b{number}") for number in range(30)], results=[ended(f"old{number}") for number in range(8)], alive=time.time() + 1000)
    with p.watch(100, 60) as terminal:
        text = terminal.until("old7")
        assert "more" not in text and "What b29 brings" in text, text
        terminal.resize(70, 16)
        text = terminal.until(lambda text: "more" in text and "lands" in text and "no room" in text)
        time.sleep(0.5)
        lines = terminal.text().splitlines()
        shown = sum("brings" in line for line in lines) - 1
        assert len(lines) <= 16 and all(len(line) <= 70 for line in lines) and f"and {30 - shown} more" in text, text
        assert terminal.picture.scrolled == 0
        terminal.resize(120, 60)
        assert "more" not in terminal.until("old7")


def only_reads(p):
    p.write(waiting=[branch("one")])
    p.ticket("waits", "8", ";minutes=30", "turns/film", asked=50)
    p.ticket("runs", f"8|{int(time.time()) - 65}", ";minutes=30", "turns/film", asked=100)

    def files():
        return {str(file.relative_to(p.main.parent)): file.stat().st_mtime_ns for file in p.main.parent.rglob("*") if file.is_file()}
    before = files()
    with p.watch() as terminal:
        terminal.until("FILM")
        time.sleep(2.5)
        terminal.type("\x03")
        assert terminal.code() == 0
    assert files() == before, set(files().items()) ^ set(before.items())


def leaves_the_terminal_right_after_an_error(p):
    p.write()
    broken = p.main / "tools/broken.py"
    broken.write_text(p.program.read_text("utf-8").replace('if __name__ == "__main__":\n    sys.exit(main())',
        'if __name__ == "__main__":\n    real = Look.again\n    def again(self):\n        if self.what: raise SystemExit("an error")\n        real(self)\n    Look.again = again\n    sys.exit(main())'), "utf-8")
    with p.watch(program=broken) as terminal:
        assert terminal.code() == 1
        time.sleep(0.3)
        assert terminal.picture.cursor and not terminal.picture.second and terminal.text() == "an error", terminal.text()


def several_at_once(p):
    p.write()
    with p.watch() as one, p.watch() as two:
        one.until("Nothing"), two.until("Nothing")
        for number in range(150):       # nobody hinders whoever writes
            p.write(waiting=[branch(f"b{number}")])
        one.until("b149"), two.until("b149")


def fits_into_every_window(p):
    """Not in a terminal: every size there is."""
    status = {"alive": time.time(), "now": p.lands("lands"), "waiting": [branch(f"b{number}", held="a file is open" if number == 0 else None, again=0) for number in range(12)],
              "results": [ended(f"old{number}", "failed" if number % 2 else "landed") for number in range(8)], "usual_seconds": 100, "main": "1234567", "not_uploaded": []}
    building = [SimpleNamespace(name=str(number), root=f"/some/w{number}", main=False, kind="big", asked=time.time(), builds=number < 2, began=time.time() if number < 2 else None) for number in range(9)]
    queue.BRANCH, queue.CALL = "main", "x"
    real, queue.settings_of_main = queue.settings_of_main, lambda: queue.understand("")
    try:
        parts = queue.parts_of_picture(status, building, None, [("film", building, "the reason")])
        idle = {**status, "now": None, "waiting": []}
        said = [" ".join(line for line in queue.picture(idle, *what)[1:4] if line and "BUILDS" not in line and "FILM" not in line)
                for what in ((building[1:2], None, [("film", building[:8], None)]), ((), None, [("film", building[:1], None), ("game", building[:1], None)]), ())]
        many = queue.picture(idle, building * 9, None, [("film", building * 9, None)])
    finally:
        queue.settings_of_main = real
    assert said[0].startswith("Nothing to swallow. 1 building, 2 running, 6 waiting to run."), said
    assert said[1].startswith("Nothing to swallow. 2 running.") and said[2].startswith("Nothing to swallow. Main is 1234567"), said
    assert "18 building, 63 waiting to build, 18 running, 63 waiting to run." in " ".join(many) and all(len(line) <= 80 for line in many), many
    everything = [line for part in parts for entry in part.entries for line in entry]
    for rows in range(1, len(everything) + 3):
        lines = queue.in_rows(parts, rows)
        assert len(lines) <= rows, (rows, lines)
        text = "\n".join(lines)
        if rows >= 26:
            assert all(each in text for each in ("lands", "a file is open", "w0", "w1", "the reason")), f"{rows} rows:\n{text}"
        for label in ("WAITING", "BUILDS", "FILM"):
            if rows >= 26 and "more" in text:
                assert label in text, text
    assert lines == everything
    assert queue.cut("abc", 5) == "abc\033[K" and queue.cut("abcde", 5) == "abcde" and queue.cut("abcdef", 5) == "abcde"
    assert queue.cut("\033[32mabcdef\033[0m", 3) == "\033[32mabc\033[0m" and queue.cut("a\x07\x1b[2Jb", 9) == "a  [2Jb\033[K" and queue.cut("\u4e2d\u4e2d", 3) == "\u4e2d"


CASES = [without_a_terminal_it_is_the_usual_one, a_queue_that_is_about_to_start_is_not_stopped, nothing_is_left_out_before_the_first_step, opens_renews_itself_and_ends_quietly, ctrl_c_ends_nobody_else, draws_only_what_has_changed, shows_builds_turns_and_why_the_first_one_waits,
         main_that_moves_or_is_uploaded_shows_at_once, goes_on_whatever_happens_to_the_files, a_stopped_landing_says_since_when_and_its_clock_stands_still, follows_the_size_of_the_window, only_reads, leaves_the_terminal_right_after_an_error,
         several_at_once, fits_into_every_window]


def play(case, top):
    start = time.time()
    try:
        case(Project(top / case.__name__))
        problem = None
    except Exception:
        problem = traceback.format_exc()
    return case.__name__.replace("_", " "), problem, time.time() - start


def look(columns=100, rows=45, seconds=5):
    terminal = Terminal([sys.executable, PROGRAM, "status", "--watch"], ROOT, CLEAN, int(columns), int(rows))
    with contextlib.closing(terminal):
        terminal.until("OUROBOROS")
        time.sleep(1)
        cost, start = terminal.cost() if WINDOWS else 0, time.time()
        time.sleep(float(seconds))
        if WINDOWS:
            took = time.time() - start
            used = terminal.cost() - cost
            print(f"{100 * used / took:.2f} % of one thread, {100 * used / took / os.cpu_count():.3f} % of the processor, over {took:.0f} s; {cost:.2f} s for the start\n")
        print(terminal.text())
        terminal.type("\x03")
        return terminal.code()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["--look"]:
        return look(*sys.argv[2:])
    cases = [case for case in CASES if len(sys.argv) < 2 or any(word in case.__name__ for word in sys.argv[1:])]
    top, bad = Path(tempfile.mkdtemp(prefix="check_live_")).resolve(), 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for name, problem, seconds in pool.map(lambda case: play(case, top), cases):
            bad += problem is not None
            print(f"{'FAILED' if problem else 'ok':<7} {name}, {seconds:.0f} s" + (f"\n{problem}" if problem else ""), flush=True)
    shutil.rmtree(top, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))
    print(f"{len(cases)} cases, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
