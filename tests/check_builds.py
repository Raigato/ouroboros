"""Checks the turns to build: whose turn it is in made-up queues, and real programs that wait for each other. About a minute.

    python tests/check_builds.py [words]     only the cases whose names have one of the words"""
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True
import ouroboros
from project import QUIET, kill, play_all

SMALL = {"files": {"a": "a\n", "ouroboros.toml": "build = 'exit 0'\n[builds]\ngap = 0.3\nbig = { free_gb = 0, load = 100, seconds = 0 }\nsmall = { free_gb = 0, load = 100, seconds = 0 }\n"}}
FULL = {"files": {**SMALL["files"], "ouroboros.toml": "[builds]\ngap = 0.3\nbig = { free_gb = 99999 }\nsmall = { free_gb = 99999 }\n"}}
SLEEP = "import sys, time; print('GO', time.time(), flush=True); time.sleep(float(sys.argv[1])); print('END', time.time(), flush=True)"


def whose_turn(p):
    """In the order they came: name, kind (old: a ticket that does not say its kind), whether it builds."""
    cases = [
        ("The first two build whatever the load", "a big 1, b big 0, c big 0", "b", "yes"),
        ("A third one if there is room", "a big 1, b big 1, c big 0, d big 0", "c", "if there is room"),
        ("The one behind it waits", "a big 1, b big 1, c big 0, d big 0", "d", "no"),
        ("A small one goes before a big one", "a big 1, b big 1, c big 0, d small 0", "d", "if there is room"),
        ("And the big one lets it", "a big 1, b big 1, c big 0, d small 0", "c", "no"),
        ("But the second in the order waits for no small one", "a big 1, c big 0, d small 1, e small 1, f small 0", "c", "yes"),
        ("Never a fifth", "a big 1, b big 1, c big 1, d big 1, e small 0", "e", "no"),
        ("A landing waits for nobody", "a big 1, b big 1, c big 1, d big 1, e landing 0", "e", "yes"),
        ("The main checkout neither", "a big 1, b big 1, c big 1, d big 1, e main 0", "e", "yes"),
        ("While the main checkout builds nobody starts besides the two", "a big 1, b big 1, c main 1, d small 0", "d", "no"),
        ("The same checkout never twice", "a big 1, a small 0", "a", "no"),
        ("Such a one keeps nobody from the place", "a big 1, b big 1, a small 0, c big 0", "c", "if there is room"),
        ("Old ones that wait keep nobody from it", "a old, b old, c old, d old, e big 0", "e", "if there is room"),
        ("Old ones that build count", "a old, b old, c big 1, d big 1, e big 0", "e", "no"),
        ("Behind an old one the second goes on, so the old ones behind it do too", "a old, b big 0, c old, d old", "b", "yes"),
    ]
    rules = SimpleNamespace(always=2, at_most=4)
    for number, (what, queue, mine, wanted) in enumerate(cases):
        folder, held, names = p.folder / "turns" / str(number), [], []
        folder.mkdir(parents=True)
        for place, ticket in enumerate(queue.split(", ")):
            name, kind, *builds = ticket.split()
            held.append(ouroboros.Ticket(folder / f"{place:019}-1"))
            held[-1].write(f"/some/{name}|{kind == 'main'}|12:00" + ("" if kind == "old" else f"|{'big' if kind == 'main' else kind}{'|1700000000' if builds == ['1'] else ''}"))
            names.append(name)
        (folder / f"{99:019}-1").write_text("/some/gone|False|12:00|big|1700000000")      # nobody holds it, as after a power cut
        last = f"{len(names) - 1 - names[::-1].index(mine):019}-1"
        answer = ouroboros.whose_turn(ouroboros.tickets(folder, clear=True), last, rules)
        assert answer == wanted, f"{what}: {answer}"
        assert len(list(folder.iterdir())) == len(names), f"{what}: the one that nobody holds is still there"
        for each in held:
            each.close()
        assert not list(folder.iterdir()), what


def begin(p, checkout, *words, seconds=3):
    """A build that only sleeps, once it has its ticket."""
    folder = p.main if checkout == "main" else p.folder / checkout
    if not folder.exists():
        p.git("worktree", "add", "-q", "--detach", str(folder), "main")
    before = set(p.tickets.glob("*-*"))
    process = p.start("build", *words, "--", "python", "-u", "-c", SLEEP, str(seconds), at=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.until(lambda: set(p.tickets.glob("*-*")) - before)
    return process


def times(processes):
    said = [process.communicate(timeout=100)[0] for process in processes]
    found = [[float(line.split()[1]) for line in text.splitlines() if line.startswith(("GO", "END"))] for text in said]
    assert all(len(each) == 2 for each in found), said
    return said, found


def in_order(p):
    """On a computer without room: two at once, in the order they came, and the main checkout at once."""
    killed = begin(p, "killed", seconds=60)
    running = [begin(p, "one", seconds=14), begin(p, "two"), begin(p, "three"), begin(p, "two"), begin(p, "main")]
    p.until(lambda: "building" in p.queue("status")[1])
    shown = p.queue("status")[1]
    time.sleep(1)
    killed.kill()
    said, ((one, one_ends), (two, two_ends), (three, _), (again, _), (main, _)) = times(running)
    assert main < two, "The main checkout builds at once, whoever waits"
    assert two < one_ends, "A build that was killed gives its place free, and two run side by side"
    assert two < three < again, f"In the order they came: {two} {three} {again}"
    assert three >= min(one_ends, two_ends), "A third one waits"
    assert again >= two_ends, "The same checkout is never built twice at once"
    assert "Waiting for a turn to build, 0 waiting before this one. Building now: killed since" in said[1] and "status" in said[1], said[1]
    assert "Workers building" in shown and "killed" in shown and "waiting for" in shown, shown
    assert not list(p.tickets.glob("*-*")), "a ticket is left"


in_order.project = FULL


def with_room(p):
    """More than two, never more than four, and a small one before the big ones."""
    running = [begin(p, f"w{number}", *(["--small"] if number == 5 else []), seconds=10) for number in range(6)]
    _, found = times(running)
    most = max(sum(begin <= at < end for begin, end in found) for at, _ in found)
    assert 2 < most <= 4, most


with_room.project = SMALL


def ends_with_its_program(p):
    """If the program that waits its turn is killed, so is the build. And whoever waits for somebody who is gone, ends."""
    build = begin(p, "a", seconds=60)
    first = build.stdout.readline()
    while not first.startswith("GO"):
        first = build.stdout.readline()
    if os.name == "nt":
        build.kill()
        assert build.communicate(timeout=10)[0] == "", "the build went on"
    else:
        build.terminate()
    hold = [begin(p, name, seconds=8) for name in ("b", "c")]
    # A program that asks for a build, and ends without waiting for it.
    # As from a script that starts python through a launcher, so it says itself who asks.
    program = [sys.executable, "-c", f"import os, subprocess, sys; subprocess.Popen([sys.executable, {str(p.main / p.program)!r}, 'build', '--for', str(os.getppid()), '--', *sys.argv[1:]]).wait()", "python", "-c", f"open({str(p.folder / 'built')!r}, 'w')"]
    folder = p.folder / "d"
    p.git("worktree", "add", "-q", "--detach", str(folder), "main")
    asker = subprocess.Popen([sys.executable, "-c", f"import subprocess, time; subprocess.Popen({program!r}, cwd={str(folder)!r}); time.sleep(60)"], env=p.environment,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)
    p.until(lambda: len(list(p.tickets.glob("*-*"))) >= 3 + (os.name != "nt"))
    kill(asker.pid)
    p.until(lambda: not any("|False|" in text and Path(text.split("|")[0]).name == "d" for text in read(p)))
    times(hold)
    assert not (p.folder / "built").exists(), "it was built for nobody"


def read(p):
    for file in p.tickets.glob("*-*"):
        try:
            yield file.read_text("utf-8")
        except OSError:
            pass


ends_with_its_program.project = FULL


def answers_like_the_command(p):
    """The exit code and the words are those of the command. The settings say what to build, and a build in a build waits for no turn."""
    code, said = p.queue("build")
    assert code == 7 and "built in game" in said, said
    inner = [sys.executable, str(p.main / p.program), "build"]
    assert p.queue("build", "--", *inner)[0] == 7
    assert p.queue("build", "--", "python", "-c", "import os; assert os.environ['OUROBOROS_TURN']")[0] == 0
    (p.main / "ouroboros.toml").write_text("")
    code, said = p.queue("build")
    assert code and "does not say how to build" in said, said
    assert not list(p.tickets.glob("*-*"))


answers_like_the_command.project = {"files": {"a": "a\n", "ouroboros.toml": "build = ['python', '-c', 'import os; print(\"built in\", os.path.basename(os.getcwd())); raise SystemExit(7)']\n"}}


def shown_apart_from_landings(p):
    """status names who builds, not at all if nobody does, and never the build of a landing."""
    said = p.queue("status")[1]
    assert "BUILDS" not in said and "Nothing to swallow. Main is" in said, said
    p.tickets.mkdir(parents=True)
    now, other = int(time.time()), subprocess.Popen([sys.executable, "-c", ""], **QUIET)
    other.wait()
    for place, (text, process) in enumerate([("one|False|12:11|big|" + str(now - 65), os.getpid()), ("two|False|12:12", os.getpid()), ("three|False|12:13", os.getpid()),
                                             ("four|False|12:14|small", os.getpid()), ("gone|False|12:15|big", other.pid), ("queue|False|12:16|landing|" + str(now - 9), os.getpid())]):
        (p.tickets / f"{(now - 100 + place) * 10 ** 7 + ouroboros.EPOCH:019}-{process}").write_text(f"/w/{text}", "utf-8")
    said = p.queue("status")[1]
    lines = [" ".join(line.split()) for line in said.splitlines()]
    assert "Nothing to swallow. 2 building, 2 waiting to build." in lines, said
    assert any(line.startswith("now one building for 1:0") for line in lines) and "now two building" in lines, said
    assert any(line.startswith("1 three waiting for 1:") for line in lines) and any(line.startswith("2 four") and "small" in line for line in lines), said
    assert "gone" not in said and "now queue" not in " ".join(said.split()) and len(list(p.tickets.glob("*-*"))) == 6, said


CASES = [whose_turn, in_order, with_room, ends_with_its_program, answers_like_the_command, shown_apart_from_landings]

if __name__ == "__main__":
    sys.exit(play_all(CASES))
