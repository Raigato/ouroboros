"""Checks the turns to build and those for other programs: whose turn it is in made-up queues, and real programs that wait for each other. About a minute.

    python tests/check_builds.py [words]     only the cases whose names have one of the words"""
import json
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


def who_must_wait(p):
    """Turns for other programs, in the order they came: name, whether it has the turn."""
    cases = [
        ("The first one goes", "a 0, b 0", "a", None),
        ("The order is strict", "a 0, b 0", "b", "1 waiting before this one"),
        ("A second one beside the first", "a 1, b 0", "b", None),
        ("No third one", "a 1, b 1, c 0", "c", "a and b are running"),
        ("Each checkout has one", "a 1, a 0", "a", "this checkout has a turn already"),
        ("and its second one keeps nobody from the place", "a 1, a 0, b 0", "b", None),
        ("Nobody goes beside another one while the computer is wanted elsewhere", "a 1, b 0 alone", "b", "a is running"),
    ]
    rule = ouroboros.understand("[turns.game]\nat_most = 2").turns["game"]
    for what, queue, mine, wanted in cases:
        queue, alone = queue.removesuffix(" alone"), queue.endswith("alone")
        made = [SimpleNamespace(name=str(place), root=f"/some/{each.split()[0]}", main=False, builds=each.endswith("1"), kind="11") for place, each in enumerate(queue.split(", "))]
        last = [each.name for each in made if each.root.endswith(mine)][-1]
        answer = ouroboros.must_wait(made, last, rule, alone)
        assert answer == wanted, f"{what}: {answer}"
    made = [SimpleNamespace(name=str(place), root=f"/some/{each}", builds=each == "b") for place, each in enumerate("aabcac")]
    assert [each.name for each in ouroboros.as_they_go(made)] == list("203145"), "status shows them in the order they go"


def last_place_for_small_ones(p):
    """With big_gb, in the order they came: name, GB, whether it has the turn."""
    usual, two_big = (ouroboros.understand(f"[turns.game]\nat_most = {places}\nbig_gb = 6\n{more}").turns["game"] for places, more in ((3, ""), (4, "at_most_big = 2")))
    single = ouroboros.understand("[turns.game]\nbig_gb = 6").turns["game"]
    last = "it is big, and the last place is for small ones"
    for what, rule, queue, wanted in [
        ("Three small ones", usual, "a 3 1, b 3 1, c 3 0", None), ("No fourth one", usual, "a 3 1, b 3 1, c 3 1, d 3 0", "a and b and c are running"),
        ("A big one first", usual, "a 10 0", None), ("A big one beside a small one", usual, "a 3 1, b 10 0", None),
        ("The third place is not for a big one", usual, "a 3 1, b 3 1, c 10 0", last), ("As much as big_gb is big", usual, "a 3 1, b 3 1, c 6 0", last),
        ("Never two big ones", usual, "a 10 1, b 6 0", "it is big, and so is a, which is running"), ("Two small ones beside a big one", usual, "a 10 1, b 3 1, c 5.9 0", None),
        ("Nobody overtakes a big one", usual, "a 3 1, b 3 1, c 10 0, d 3 0", "1 waiting before this one"),
        ("Two big ones, if the settings say so", two_big, "a 10 1, b 10 0", None), ("but not three", two_big, "a 10 1, b 10 1, c 10 0", "it is big, and so are a and b, which are running"),
        ("A single place is for all", single, "a 10 0", None)]:
        made = [SimpleNamespace(name=str(place), root=f"/some/{name}", main=False, builds=has == "1", kind=needs) for place, (name, needs, has) in enumerate(each.split() for each in queue.split(", "))]
        answer = ouroboros.must_wait(made, made[-1].name, rule, False)
        assert answer == wanted, f"{what}: {answer}"


def small_ones_pass_a_big_one(p):
    """Who may start, with made-up numbers of the card, in the order they came: name, GB, whether it has the turn. The last word: since how many minutes the first one waits."""
    rule = ouroboros.understand("[turns.game]\nat_most = 4\nbig_gb = 6").turns["game"]
    strict = ouroboros.understand("[turns.game]\nat_most = 4\nbig_gb = 6\npass_big = 0").turns["game"]
    limit, folder, before = SimpleNamespace(card_memory=90), p.folder / "turns", ouroboros.card
    (folder / "start").mkdir(parents=True)
    three, four = "a 2 1, b 2 1, c 2 1, ", "a 2 1, b 2 1, c 2 1, d 2 1, "
    try:
        for what, rule_, used, queue, waited, may in [
            ("The last place, which the big one may not have", rule, 5, three + "X 9 0, d 2 0, e 2 0", 0, "d"),
            ("Another big one is running", rule, 5, "Z 9 1, X 9 0, d 2 0, e 2 0", 0, "d"),
            ("The card has no room for the big one", rule, 8, "a 2 1, X 9 0, d 2 0, e 2 0", 0, "d"),
            ("Nor by what the running ones have said", rule, 1, "a 5 1, b 5 1, X 9 0, d 2 0", 0, "d"),
            ("The big one can start, so nobody passes it", rule, 3, "a 2 1, X 9 0, d 2 0", 0, "X"),
            ("Just before the time is over", rule, 5, three + "X 9 0, d 2 0", 4.9, "d"),
            ("After it nobody passes", rule, 5, three + "X 9 0, d 2 0", 5.1, ""),
            ("and as soon as there is room the big one goes", rule, 5, "a 2 1, b 2 1, X 9 0, d 2 0", 5.1, "X"),
            ("Never, if the settings say so", strict, 5, three + "X 9 0, d 2 0", 0, ""),
            ("Four small ones run and a fifth one waits", rule, 5, four + "e 2 0", 0, ""), ("also behind a big one", rule, 5, four + "X 9 0, e 2 0", 0, ""),
            ("A second big one does not pass the first one, but small ones pass both", rule, 5, three + "X 9 0, Y 7 0, d 2 0", 0, "d"),
            # A measurement holds its turn with one ticket, and the line with a second one that never starts. It asks for both at once and begins when nobody stands before them.
            ("Nobody passes a small one", rule, 3, "m 0 1, w 0 0, d 2 0, e 0 0", 0, "w"), ("nor does a big one", rule, 3, "m 0 1, w 0 0, X 9 0, d 2 0", 0, "w"),
            ("nor anybody behind it, when a big one stands before both", rule, 3, "Z 9 1, X 9 0, m 0 0, w 0 0, Y 9 0, d 2 0", 0, "m"),
            ("with the time over neither", rule, 3, "Z 9 1, X 9 0, m 0 0, w 0 0, Y 9 0, d 2 0", 6, "")]:
            ouroboros.card = lambda: (50, used, 16)
            made = [SimpleNamespace(name=f"{place}", root=f"/some/{name}", main=False, builds=has == "1", kind=needs) for place, (name, needs, has) in enumerate(each.split() for each in queue.split(", "))]
            for old in (folder / "start").iterdir():
                old.unlink()
            if (first := ouroboros.first_to_wait(made)) and ouroboros.is_big(first, rule_):
                (folder / first.name).touch()
                ouroboros.first_since(folder, first)
                past = time.time() - waited * 60
                os.utime(folder / "start" / f"first-{first.name}", (past, past))
            may_start = [ouroboros.name_of_build(each) for each in made if not each.builds and not ouroboros.must_wait(
                made, each.name, rule_, False, lambda big: ouroboros.may_be_passed(folder, made, big, rule_, limit, False)) and not ouroboros.full_card(made, rule_, limit, float(each.kind), ouroboros.card())]
            assert may_start == may.split(), f"{what}: {may_start}"
    finally:
        ouroboros.card = before
    for old in (folder / "start").iterdir():
        old.unlink()
    (folder / "8").touch()
    since = ouroboros.first_since(folder, SimpleNamespace(name="8"))
    (folder / "start/first-7").touch()
    time.sleep(0.1)
    assert abs(ouroboros.first_since(folder, SimpleNamespace(name="8")) - since) < 0.05, "the time does not begin anew"
    (folder / "9").touch()
    ouroboros.first_since(folder, SimpleNamespace(name="9"))
    assert sorted(each.name for each in (folder / "start").iterdir()) == ["first-8", "first-9"], "that of a ticket that is gone is still there"


def big_one_gets_its_turn(p):
    """Real programs, four places. Three small ones run and a big one waits: the fourth place goes to a small one, and one that is killed frees its place
    for the next. Then the time is over: the small ones that still wait stay behind, and the big one starts."""
    folder = p.tickets / "turns/game"

    def ask(who, needs, seconds):
        before = set(folder.glob("*-*"))
        process = p.start("turn", "game", "--as", who, "--card-gb", str(needs), "--", "python", "-u", "-c", SLEEP, str(seconds), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        p.until(lambda: set(folder.glob("*-*")) - before)
        return process

    def running():
        return {each.root for each in ouroboros.tickets(folder) if each.builds}
    all_ = {who: ask(who, 1, seconds) for who, seconds in (("a", 90), ("b", 40), ("c", 40))}
    p.until(lambda: running() == {"a", "b", "c"})
    all_["big"] = ask("big", 6, 1)
    p.until(lambda: "it is big, and the last place is for small ones; small ones may pass it until" in " ".join(p.queue("status")[1].split()))
    p.until(lambda: "small ones may pass it" in (json.loads((folder / "start/why").read_text("utf-8"))["why"] or ""))
    all_["d"] = ask("d", 1, 40)
    p.until(lambda: "d" in running())
    all_["e"], all_["f"] = ask("e", 1, 20), ask("f", 1, 1)
    time.sleep(4)
    assert running() == {"a", "b", "c", "d"}, f"no fifth one: {running()}"
    kill(all_["a"].pid)
    p.until(lambda: "e" in running())
    assert running() == {"b", "c", "d", "e"}, f"e before f, in the place of the one that was killed: {running()}"
    first = next((folder / "start").glob("first-*"))
    os.utime(first, (time.time() - 600, time.time() - 600))
    said, seen = times([all_["big"], all_["f"]])
    assert "nobody passes it any more" in said[0], said
    assert seen[0][0] <= seen[1][0], f"the big one starts before the small one behind it: {said}"
    for who in "bcde":
        all_[who].communicate(timeout=90)


def room_on_the_card(p):
    """What is lacking, with made-up numbers of the computer."""
    rule = ouroboros.understand("[turns.game]").turns["game"]
    limit, one = SimpleNamespace(card_memory=90), [SimpleNamespace(builds=True)]
    before = ouroboros.card, ouroboros.memory, ouroboros.processor
    try:
        ouroboros.memory, ouroboros.processor = lambda: (32, 50), lambda: 50
        for what, card, needs, queue, since, wanted in [
            ("Room", (50, 3, 16), 11, [], 99, None), ("Too much of it is in use", (50, 6, 16), 11, [], 99, "is full: 6 of 16 GB are in use, 11 more"),
            ("A small one has room there", (50, 6, 16), 3, [], 99, None), ("It has much to do", (90, 3, 16), 3, [], 99, "graphics card is busy: 90 %"),
            ("Nobody says anything about a card", None, 11, [], 99, None), ("The last start does not show yet", (50, 3, 16), 3, one, 5, "just started"),
            ("But it does not matter once that one is gone", (50, 3, 16), 3, [], 5, None)]:
            ouroboros.card = lambda: card
            answer = ouroboros.lacks(queue, rule, limit, needs, since)
            assert wanted in answer if wanted else answer is None, f"{what}: {answer}"
        big, some = ouroboros.understand("[turns.game]\nat_most = 3\nbig_gb = 6").turns["game"], [SimpleNamespace(builds=True, kind="10"), SimpleNamespace(builds=True, kind="3")]
        for what, rule_, used, running, wanted in [
            ("Those who run have not taken their memory yet", big, 2, some, "is full: those running now need 13 of 16 GB, 3 more"),
            ("Without big_gb only the card counts", rule, 2, some, None), ("There is room for what they say", big, 2, some[:1], None),
            ("It is full, whatever they say", big, 12, some[1:], "is full: 12 of 16 GB are in use, 3 more"),
            ("Who waits has not taken anything", big, 2, [SimpleNamespace(builds=False, kind="10"), *some[1:]], None)]:
            ouroboros.card = lambda: (50, used, 16)
            answer = ouroboros.lacks(running, rule_, limit, 3, 99)
            assert wanted in answer if wanted else answer is None, f"{what}: {answer}"
        settings = ouroboros.understand("[limit]\nfree_gb = 10\n[builds]\nneeds_gb = 16")
        waits, builds_ = (SimpleNamespace(name=name, builds=has) for name, has in (("1", False), ("2", True)))
        real, found, ouroboros.CACHE = ouroboros.tickets, [], p.cache
        ouroboros.tickets = lambda *_: found
        try:
            for what, free, found, mine, wanted in [
                ("Enough", (10, 50), [], None, None), ("Too little", (9, 50), [waits], None, "9 GB are free, 10 are needed for something new to begin"),
                ("A build that runs may still take much", (25, 50), [waits, builds_], "1", "25 GB are free, 26 are needed for something new to begin beside a build"),
                ("Room beside a build", (26, 50), [builds_], None, None), ("Its own build does not count", (10, 50), [builds_], "2", None),
                ("A system that does not say it", (0, 0), [], None, None)]:
                ouroboros.memory = lambda: free
                answer = ouroboros.lack_of_memory(settings, mine)
                assert (wanted in answer if wanted else answer is None), f"{what}: {answer}"
            ouroboros.memory = lambda: (1, 99)
            assert ouroboros.lack_of_memory(ouroboros.understand("")) is None, "without the setting nobody looks"
        finally:
            ouroboros.tickets, ouroboros.memory = real, lambda: (32, 50)
        ouroboros.card, ouroboros.processor = lambda: None, lambda: 95
        assert "the processor is busy" in ouroboros.lacks([], rule, limit, 0, 99)
    finally:
        ouroboros.card, ouroboros.memory, ouroboros.processor = before


GAME = "[turns.game]\nat_most = 1\nseconds = 0\nfree_gb = 0\nload = 100\ncard_load = 100\n[limit]\nprocessor = 50\n"
LATE = GAME.replace("free_gb = 0", "free_gb = 99999\npatience = 0.05")
COUNT = """
import ctypes, os
if os.name == 'nt':
    windows, mine, there = ctypes.WinDLL('kernel32'), ctypes.c_size_t(), ctypes.c_size_t()
    windows.GetCurrentProcess.restype = ctypes.c_void_p
    windows.GetProcessAffinityMask(ctypes.c_void_p(windows.GetCurrentProcess()), ctypes.byref(mine), ctypes.byref(there))
    windows.SetProcessAffinityMask(ctypes.c_void_p(windows.GetCurrentProcess()), there)     # as some programs do; it must not help
    windows.GetProcessAffinityMask(ctypes.c_void_p(windows.GetCurrentProcess()), ctypes.byref(mine), ctypes.byref(there))
    print('THREADS', mine.value.bit_count(), there.value.bit_count())
elif hasattr(os, 'sched_getaffinity'):
    print('THREADS', len(os.sched_getaffinity(0)), os.cpu_count())
"""


def turn_for_a_program(p):
    """One after the other, with the words and the exit code of the program, on some of the threads only. Too long ends it. Names that are not there are said."""
    def start(who, *words, options=()):
        before = set(folder.glob("*-*"))
        process = p.start("turn", "game", "--as", who, *options, "--", "python", "-u", "-c", *words, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        p.until(lambda: set(folder.glob("*-*")) - before)
        return process
    folder = p.tickets / "turns/game"
    one, two = start("one", SLEEP, "4"), start("two", SLEEP, "1")
    p.until(lambda: "running for" in p.queue("status")[1])
    shown = p.queue("status")[1]
    said, ((_, one_ends), (two_starts, _)) = times([one, two])
    assert two_starts >= one_ends and "Waiting for the turn game: one is running." in said[1], said
    assert "GAME" in shown and "one" in shown and "waits for" in shown, shown
    code, said = p.queue("turn", "game", "--", "python", "-c", COUNT + "\nraise SystemExit(7)")
    assert code == 7, said
    if "THREADS" in said:
        some, there = map(int, said.split("THREADS")[1].split()[:2])
        assert there == 1 or some <= there / 2, said
    itself = f"import os, subprocess, sys; subprocess.run([sys.executable, {str(p.main / p.program)!r}, 'limit', '--for', str(os.getpid())], check=True); subprocess.run([sys.executable, '-c', {COUNT!r}])"
    for folder_ in (p.main, p.folder):      # the second one is outside of the project
        said = subprocess.run([sys.executable, "-c", itself], cwd=folder_, env=p.environment, capture_output=True, text=True, **QUIET)
        assert said.returncode == 0, said.stderr
        if "THREADS" in said.stdout:
            some, there = map(int, said.stdout.split("THREADS")[1].split()[:2])
            assert there == 1 or some <= there / 2, "a program that has asked for the limit itself: " + said.stdout + said.stderr
    p.write(p.folder / "game", {"ouroboros.toml": GAME.replace("processor = 50", "processor = 100").replace("turns.game", "turns.other")})
    assert p.queue("turn", "game", "--", "python", "-c", "")[0] == 0, "the turns of main count, not those of a checkout"
    p.git("checkout", "-q", "--", "ouroboros.toml")
    code, said = p.queue("turn", "game", "--minutes", "0.05", "--", "python", "-c", "import time; time.sleep(60)")
    assert code == 1 and "Not done after" in said, said
    inner = [sys.executable, str(p.main / p.program), "turn", "game", "--", "python", "-c", "raise SystemExit(5)"]
    assert p.queue("turn", "game", "--", *inner)[0] == 5, "a turn in a turn waits for itself"
    assert "There are: game." in p.queue("turn", "film", "--", "x")[1]
    outside = p.start("turn", "game", "--as", "outside", "--", "python", "-c", "print('ran')", at=p.folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert "ran" in outside.communicate(timeout=60)[0]
    assert not list(folder.glob("*-*")), "a ticket is left"


def one_start_after_the_other(p):
    """Three that ask in the same moment, with a place for each: each start is seen before the next one, so what the first one needs shows by then."""
    said, seen = times([p.start("turn", "game", "--as", who, "--", "python", "-u", "-c", SLEEP, "14", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                        for who in ("one", "two", "three")])
    starts = sorted(start for start, _ in seen)
    assert all(later - earlier >= 3 for earlier, later in zip(starts, starts[1:])), f"{starts} {said}"
    assert starts[-1] < min(end for _, end in seen), f"all three at once: {seen} {said}"


def looks_again_before_it_starts(p):
    """Another one begins between the look at the card and the start: then it waits, as what that one needs does not show yet."""
    settings = ouroboros.understand("[turns.game]\nat_most = 3\nfree_gb = 0\nload = 100\ncard_load = 100")
    since, folder = [99, 99, 0, 0, 0], p.folder / "turns"
    before = ouroboros.since_start, ouroboros.turn_folder, ouroboros.settings_of_main, ouroboros.is_wanted_elsewhere
    try:
        ouroboros.since_start = lambda _: since.pop(0) if since else 99
        ouroboros.turn_folder, ouroboros.settings_of_main, ouroboros.is_wanted_elsewhere = lambda *_: folder, lambda: settings, lambda _: False
        folder.mkdir()
        other = ouroboros.Ticket(folder / f"{1:019}-{os.getpid()}")
        other.write(f"other|False|12:00|3|{int(time.time())}")
        held = ouroboros.wait_for_turn("game", settings, "mine", 0, lambda: False, lambda _: None)
        held.close()
        other.close()
        assert not since, f"it did not look again: {since}"
    finally:
        ouroboros.since_start, ouroboros.turn_folder, ouroboros.settings_of_main, ouroboros.is_wanted_elsewhere = before


def turn_that_is_held(p):
    """For scripts that start the program themselves: until their input ends, or the process they name, and never longer than it may take."""
    folder = p.tickets / "turns/game"

    def hold(who, *options):
        process = p.start("turn", "game", "--hold", "--as", who, *options, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = process.stdout.readline()
        while line and line != "TURN\n":
            line = process.stdout.readline()
        assert line, "it never had the turn"
        return process
    one = hold("one")
    waits = p.start("turn", "game", "--hold", "--as", "two", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.until(lambda: len(list(folder.glob("*-*"))) == 2)
    waits.stdin.close()
    assert waits.wait(20) == 1 and "TURN\n" not in waits.stdout.read(), "who has gone gets no turn"
    one.stdin.close()
    assert one.wait(20) == 0
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **QUIET)
    two = hold("two")
    two.stdin.write(f"{program.pid}\n")
    two.stdin.close()
    time.sleep(2)
    assert two.poll() is None and list(folder.glob("*-*")), "it lasts as long as the program"
    kill(program.pid)
    assert two.wait(20) == 0
    long = hold("long", "--minutes", "0.03")
    assert long.wait(20) == 0 and "The turn is over" in long.stdout.read()
    assert not list(folder.glob("*-*")), "a ticket is left"


def goes_on_without_room(p):
    """Something that knows no turns fills the computer: after a while the next one goes on, but alone."""
    code, said = p.queue("turn", "game", "--", "python", "-c", "print('ran')")
    assert code == 0 and "memory is short" in said and "so it goes on all the same, alone" in said and "ran" in said, said


def no_build_without_memory(p):
    """It waits, status says why, and after a while it goes on. The main checkout waits for nobody."""
    waits = begin(p, "one")
    p.until(lambda: "No other one begins now: memory is short" in p.queue("status")[1])
    assert begin(p, "main").wait(20) == 0 and waits.poll() is None, "the main checkout has waited"
    said = waits.communicate(timeout=60)[0]
    assert waits.returncode == 0 and "Memory is short" in said and "it goes on all the same" in said and "END" in said, said


def no_build_beside_one_that_needs_much(p):
    said, ((_, one_ends), (two_starts, _)) = times([begin(p, "one", seconds=6), begin(p, "two")])
    assert two_starts >= one_ends and "beside a build" in said[1] and "all the same" not in said[1], said


def no_turn_without_memory(p):
    code, said = p.queue("turn", "game", "--", "python", "-c", "print('ran')")
    assert code == 0 and "are needed for something new to begin" in said and "all the same, alone" in said and "ran" in said, said


def follows_new_rules(p):
    """Who waits already does not go on waiting by rules that main has no more."""
    waits = p.start("turn", "game", "--", "python", "-c", "print('ran')", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert "memory is short" in waits.stdout.readline()
    p.write(p.main, {"ouroboros.toml": GAME})
    p.git("commit", "-qam", "Games need less room")
    said = waits.communicate(timeout=60)[0]
    assert waits.returncode == 0 and "ran" in said and "all the same" not in said, said


follows_new_rules.project = {"files": {"a": "a\n", "ouroboros.toml": LATE.replace("patience", "minutes = 30\npatience = 10 #")}}
big_one_gets_its_turn.project = {"files": {"a": "a\n", "ouroboros.toml": GAME.replace("at_most = 1", "at_most = 4\nbig_gb = 6").replace("[limit]", "[limit]\ncard_memory = 100000")}}
turn_for_a_program.project = turn_that_is_held.project = {"files": {"a": "a\n", "ouroboros.toml": GAME}}
one_start_after_the_other.project = {"files": {"a": "a\n", "ouroboros.toml": GAME.replace("at_most = 1\nseconds = 0", "at_most = 3\nseconds = 4")}}
no_build_without_memory.project = {"files": {"a": "a\n", "ouroboros.toml": "[limit]\nfree_gb = 99999\npatience = 0.2\n"}}
no_build_beside_one_that_needs_much.project = {"files": {"a": "a\n", "ouroboros.toml": "[limit]\nfree_gb = 0.001\n[builds]\nneeds_gb = 99999\n"}}
no_turn_without_memory.project = {"files": {"a": "a\n", "ouroboros.toml": GAME.replace("at_most = 1", "at_most = 1\npatience = 0.05").replace("[limit]", "[limit]\nfree_gb = 99999")}}
goes_on_without_room.project = {"files": {"a": "a\n", "ouroboros.toml": LATE}}

CASES = [whose_turn, in_order, with_room, ends_with_its_program, answers_like_the_command, shown_apart_from_landings,
         who_must_wait, last_place_for_small_ones, small_ones_pass_a_big_one, big_one_gets_its_turn, room_on_the_card, looks_again_before_it_starts, turn_for_a_program, one_start_after_the_other, turn_that_is_held, goes_on_without_room, no_build_without_memory,
         no_build_beside_one_that_needs_much, no_turn_without_memory, follows_new_rules]

if __name__ == "__main__":
    sys.exit(play_all(CASES))
