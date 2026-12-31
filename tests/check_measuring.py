"""Checks who may pass a measurement that waits for running games (turn <name> --alone), and which work goes first in every line
([first] in the settings), also beside older copies of the script.

    python tests/check_measuring.py

The lines are in folders of their own, so nobody waits for this and it waits for nobody. About 30 seconds.
Ends with 1 if something is wrong.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
import ouroboros as queue
from project import QUIET

WORK = Path(tempfile.mkdtemp(prefix="check_measuring_"))
CLEAN = {name: value for name, value in os.environ.items() if name != "OUROBOROS_TURNS"} | {"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
OLD = {"d015cb7": "before measurements were a kind of their own", "523e572": "before anybody could pass"}
GAMES = WORK / "games"        # a project whose settings have turns
failed = 0

# A program in a line of its own. What the computer does meanwhile must not count: only the line is asked.
PROGRAM = """
import sys; sys.path.insert(0, r"{folder}")
import ouroboros as queue
queue.lack_of_memory = lambda *_: None
queue.lacks = lambda *_: None
queue.is_wanted_elsewhere = lambda *_: False
real = queue.settings_of_main
def settings():
    found = real()
    found.turns["game"].seconds = 0
    return found
queue.settings_of_main = settings
sys.exit(queue.main())
"""


def check(good: object, what: str) -> None:
    global failed
    failed += 0 if good else 1
    print(f"{'ok     ' if good else 'FAILED '} {what}", flush=True)


def line(words: str) -> list:
    """In the order they came: name, GB, allowed minutes (? if the ticket does not say them), and for one that runs +, with since how many minutes.
    A measurement has alone in place of GB, and stands there with its second ticket."""
    found = []
    for each in words.split(", "):
        name, needs, minutes, *runs = each.split()
        began = time.time() - float(runs[0][1:]) * 60 if runs else None
        found.append(SimpleNamespace(root=f"/some/{name}", main=False, kind="0" if needs == "alone" else needs, minutes=None if minutes == "?" else float(minutes),
                                     alone=needs == "alone", kept=False, began=began, builds=bool(runs)))
        if needs == "alone":
            found.append(SimpleNamespace(root=f"kept free by {name}", main=False, kind="0", minutes=None, alone=True, kept=True, began=None, builds=False))
    for place, each in enumerate(found):
        each.name = f"{place:03}"
    return found


def rule_for_one_moment() -> None:
    settings = queue.understand("[turns.game]\nat_most = 4\nbig_gb = 6\nminutes = 30")
    rule, limit = settings.turns["game"], SimpleNamespace(card_memory=90)
    real, queue.card = queue.card, lambda: (10, 3, 16)
    folder = WORK / "moment"
    (folder / "start").mkdir(parents=True)
    try:
        for what, words, may in [
            ("A measurement waits while a game runs, and a game that surely ends before that one may pass", "a 2 20 +5, M alone 10, b 2 14", "b"),
            ("One that could end later may not", "a 2 20 +5, M alone 10, b 2 16", ""),
            ("The latest one that runs counts", "a 2 20 +5, c 2 5 +1, M alone 10, b 2 14", "b"),
            ("One that names no minutes counts with the full limit", "a 2 20 +5, M alone 10, b 2 ?", ""),
            ("which can be enough", "a 2 40 +5, M alone 10, b 2 ?", "b"),
            ("A running one of an old copy says no minutes, so it allows nobody to pass", "a 2 ? +1, M alone 10, b 2 1", ""),
            ("It does not count beside one that says them", "a 2 ? +1, c 2 10 +1, M alone 10, b 2 8", "b"),
            ("Past its time nobody passes any more", "a 2 20 +21, M alone 10, b 2 1", ""),
            ("Once nothing runs the measurement is next, and nobody passes it", "M alone 10, b 2 1", "M"),
            ("While it runs nobody begins", "M alone 10 +1, b 2 1, c 9 1, N alone 5", ""),
            ("A short one passes a long one that has to wait for the measurement anyway", "a 2 20 +5, M alone 10, b 2 30, c 2 10", "c"),
            ("Of those who may pass, the order stays", "a 2 20 +5, M alone 10, b 2 9, c 2 3", "b"),
            ("Never a fifth one", "a 2 20 +5, c 2 9 +1, d 2 9 +1, e 2 9 +1, M alone 10, b 2 3", ""),
            ("A second measurement passes nobody", "a 2 20 +5, M alone 10, N alone 1", ""),
            ("and a game may pass both", "a 2 20 +5, M alone 10, N alone 1, b 2 3", "b"),
            ("A big one may pass too", "a 2 20 +5, M alone 10, B 9 6", "B"),
            ("but not into the last place, and then a small one passes it", "a 2 20 +5, c 2 9 +1, d 2 9 +1, M alone 10, X 9 6, b 2 3", "b"),
            ("Behind a big one that waits before the measurement nobody passes: it could keep both waiting", "a 2 20 +5, c 2 9 +1, d 2 9 +1, X 9 6, M alone 10, b 2 3", ""),
            ("nor behind a small one", "a 2 20 +5, c 2 9 +1, d 2 9 +1, e 2 9 +1, f 2 9, M alone 10, b 2 3", ""),
        ]:
            made = line(words)
            passes = lambda big: queue.may_be_passed(folder, made, big, rule, limit, False)  # noqa: B023, E731
            for each in made:
                (folder / each.name).touch()
            found = [queue.name_of_build(each) for each in made if not each.builds and not each.kept and not queue.must_wait(made, each.name, rule, False, passes)
                     and not queue.full_card(made, rule, limit, float(each.kind), queue.card())]
            check(found == may.split(), f"{what}: {' '.join(found) or 'nobody'}")
            shutil.rmtree(folder / "start")
            (folder / "start").mkdir()
    finally:
        queue.card = real


def order(words: str) -> list:
    """A line as line() makes it, but with 1st behind whoever goes first, and old behind a ticket of an older copy."""
    made = []
    for each in words.split(", "):
        plain = [word for word in each.split() if word not in ("1st", "old")]
        for one in line(" ".join(plain)):
            one.first, one.name = "1st" in each, f"{len(made):03}"
            one.minutes = None if "old" in each else one.minutes
            made.append(one)
    return queue.in_line(made)


def who_goes_first() -> None:
    settings = queue.understand("[turns.game]\nat_most = 4\nbig_gb = 6\nminutes = 30")
    rule, limit, used = settings.turns["game"], SimpleNamespace(card_memory=90), [3]
    real, queue.card = queue.card, lambda: (10, used[0], 16)
    folder = WORK / "first"
    (folder / "start").mkdir(parents=True)
    try:
        for what, gb, words, may in [
            ("Work that goes first stands before all who wait", 3, "a 2 20 +5, b 2 5, F 2 5 1st", "F"),
            ("Two of them keep their order", 3, "a 2 20 +5, b 2 5, F 2 5 1st, G 2 5 1st", "F"),
            ("It does not run alone: once it has begun the next one goes", 3, "a 2 20 +5, b 2 30, F 2 5 +1 1st", "b"),
            ("Without room for it a short game may use the place", 6, "a 2 20 +5, b 2 14, F 9 5 1st", "b"),
            ("but not one that could delay it", 6, "a 2 20 +5, b 2 16, F 9 5 1st", ""),
            ("It takes the place that gets free, not a short one", 3, "a 2 20 +5, c 2 9 +1, d 2 9 +1, b 2 1, F 2 5 1st", "F"),
            ("Never a fifth one", 3, "a 2 20 +5, c 2 9 +1, d 2 9 +1, e 2 9 +1, b 2 1, F 2 5 1st", ""),
            ("It stands before a measurement that waits", 3, "a 2 20 +5, M alone 9, F 2 30 1st", "F"),
            ("but never begins beside one that runs", 3, "M alone 9 +1, F 2 5 1st", ""),
            ("A measurement of its own waits for those who run, and short games pass", 3, "a 2 20 +5, b 2 14, M alone 5 1st", "b"),
            ("and is next before all others", 3, "b 2 14, N alone 5, M alone 5 1st", "M"),
            ("An older ticket that says it needs nothing may hold the line, so nobody passes it", 3, "w 0 ? old, F 2 5 1st", "w"),
            ("and whoever stands before that one does not wait for it either", 3, "b 2 5, w 0 ? old, F 2 5 1st", "b"),
        ]:
            used[0], made = gb, order(words)
            passes = lambda one: queue.may_be_passed(folder, made, one, rule, limit, False)  # noqa: B023, E731
            found = [queue.name_of_build(each) for each in made if not each.builds and not each.kept and not queue.must_wait(made, each.name, rule, False, passes)
                     and not queue.full_card(made, rule, limit, float(each.kind), queue.card())]
            check(found == may.split(), f"{what}: {' '.join(found) or 'nobody'}")
    finally:
        queue.card = real
    builds = SimpleNamespace(always=2, at_most=4)
    for what, words, mine, wanted in [
        ("A build that goes first is next, before one that has waited longer", "a big 1 +1, b big 1, c big 1, F big 1 1st", "F", "yes"),
        ("and the one that was next waits until it has begun", "a big 1 +1, b big 1, c big 1, F big 1 1st", "b", "no"),
        ("but no longer", "a big 1 +1, b big 1, c big 1, F big 1 +1 1st", "b", "yes"),
        ("It stops nobody and takes no place beyond the limit", "a big 1 +1, b big 1 +1, c big 1 +1, d big 1 +1, F big 1 1st", "F", "no"),
        ("With two that run it needs room, as all do", "a big 1 +1, b big 1 +1, c small 1, F big 1 1st", "F", "if there is room"),
        ("and a small one lets it go first", "a big 1 +1, b big 1 +1, c small 1, F big 1 1st", "c", "no"),
        ("Without such work nothing is different", "a big 1 +1, b big 1 +1, c big 1, d small 1", "d", "if there is room")]:
        made = order(words)
        found = queue.whose_turn(made, next(each.name for each in made if queue.name_of_build(each) == mine), builds)
        check(found == wanted, f"{what}: {found}")


def by_its_files() -> None:
    """What makes work go first is what it changes, against main, whoever hands it in or asks."""
    project = WORK / "project"
    project.mkdir()
    env = CLEAN | {"LOCALAPPDATA": str(WORK / "project_cache"), "XDG_CACHE_HOME": str(WORK / "project_cache")}

    def git(*words: str, at: Path = project) -> str:
        return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *words], cwd=at, env=env, capture_output=True, text=True, check=True, **QUIET).stdout.strip()

    def ask(*words: str, at: Path = project) -> str:
        done = subprocess.run([sys.executable, str(project / "ouroboros.py"), *words], cwd=at, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", **QUIET, timeout=60)
        return done.stdout + done.stderr

    def write(folder: Path, **files: str) -> None:
        for name, text in files.items():
            path = folder / name.replace("__", "/").replace("_dot_", ".")
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, "utf-8")

    shutil.copyfile(ROOT / "ouroboros.py", project / "ouroboros.py")
    settings = "build = 'exit 0'\n[first]\nfiles = ['ouroboros.py', 'ouroboros.toml']\nwhy = 'the queue itself'\n[turns.game]\nseconds = 0\nfree_gb = 0\nload = 100\ncard_load = 100\n"
    write(project, ouroboros_dot_toml=settings, a="a", docs__a_dot_md="a", _dot_gitignore="__pycache__/\n")
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-qm", "Start")
    lock_folder = project / ".git" / "ouroboros"
    for name, files in {"game": {"a": "b"}, "mixed": {"a": "c", "ouroboros_dot_toml": settings + "# x\n"}, "tool": {"ouroboros_dot_toml": settings + "# y\n", "docs__a_dot_md": "b"}}.items():
        folder = WORK / f"worker_{name}"
        git("worktree", "add", "-q", "-b", name, str(folder))
        write(folder, **files)
        git("commit", "-qam", f"Work of {name}", at=folder)
    code = f"""
import sys; sys.path.insert(0, {str(project)!r}); sys.dont_write_bytecode = True
import ouroboros as queue, json, time
queue.find_places()
for number, name in enumerate(("game", "mixed", "tool")):
    queue.write_json(queue.waiting_file(name), dict(branch=name, title=name, given=None, worker=None, commit=queue.git("rev-parse", name), at=time.time() + number))
queue.write_status()
print([each["branch"] for each in queue.waiting()])
print([each["first"] for each in queue.read_json(queue.HOME / "status.json")["waiting"]])
print("\\n".join(queue.picture(queue.read_json(queue.HOME / "status.json"))))
"""
    lock_folder.mkdir(exist_ok=True)
    said = subprocess.run([sys.executable, "-c", code], cwd=project, env=env, capture_output=True, text=True, encoding="utf-8", **QUIET)
    lines = (said.stdout + said.stderr).splitlines()
    check(lines[:2] == ["['tool', 'game', 'mixed']", "['the queue itself', None, None]"],
          f"A branch goes first that changes the named files and at most docs and tests besides, not one with other work: {lines[:2]}")
    check(any("goes first: the queue itself" in line for line in lines), "and status says why")
    check(queue.read_json(lock_folder / "about.json")["first"] == "the queue itself", "The panel can read why, too")
    look = "import os, glob; print('TICKET', *[open(f).read() for f in glob.glob(os.environ['LOCALAPPDATA'] + '/ouroboros/builds/{}*-*')])"
    for name, wanted in (("game", False), ("mixed", False), ("tool", True)):
        folder = WORK / f"worker_{name}"
        for words, where in ((("turn", "game"), "turns/game/"), (("build",), "")):
            said = ask(*words, "--", sys.executable, "-c", look.format(where), at=folder)
            check("TICKET /" not in said and "TICKET " in said and (";first" in said) == wanted, f"The same for {words[0]} in the workspace {name}: {'first' if wanted else 'as usual'}")
    game = WORK / "worker_game"
    (game / "deep").mkdir()
    for who, at, wanted, what in ((game.name, game, True, "A turn with the name of the worktree it is asked from says which one that is"), (game.name, game / "deep", True, "also from a folder in it"),
                                  ("Pictures", game, False, "one with another name does not"), (game.name, project, False, "nor one from elsewhere")):
        said = ask("turn", "game", "--as", who, "--", sys.executable, "-c", look.format("turns/game/"), at=at)
        check(f"TICKET {who}|False|" in said and (f";from={game}|" in said) == wanted and (";from=" in said) == wanted, what)
    write(WORK / "worker_tool", b="new")
    said = ask("turn", "game", "--", sys.executable, "-c", look.format("turns/game/"), at=WORK / "worker_tool")
    check("TICKET " in said and ";first" not in said, "Other work that is not committed yet counts too")
    said = ask("turn", "game", "--", sys.executable, "-c", look.format("turns/game/"))
    check("TICKET " in said and ";first" not in said, "The main checkout is no work of its own")
    write(WORK / "worker_game", ouroboros_dot_toml=settings.replace("'ouroboros.py'", "'a'"))
    said = ask("turn", "game", "--", sys.executable, "-c", look.format("turns/game/"), at=WORK / "worker_game")
    check("TICKET " in said and ";first" not in said, "Nobody can name their own files: the settings of main count")


def chain() -> None:
    """Whoever passes never moves the latest moment, however many do: games with random minutes, each started as soon as it may."""
    import random
    rule, real, worst = queue.understand("[turns.game]\nat_most = 4\nminutes = 30").turns["game"], time.time, 0
    for seed in range(60):
        dice, now = random.Random(seed), [1_800_000_000.0]
        queue.time.time = lambda: now[0]
        try:
            made = line("a 2 20 +5, M alone 10")
            made += [SimpleNamespace(name=f"{number:03}", root=f"/some/{number}", main=False, kind="2", minutes=dice.randint(1, 25), alone=False, kept=False, began=None, builds=False)
                     for number in range(10, 25)]
            latest = made[0].began + 20 * 60
            while any(each.builds for each in made):
                now[0] += 5
                made = [each for each in made if not each.builds or now[0] < each.began + each.minutes * 60]
                for each in made:
                    if not each.builds and not each.kept and not each.alone and not queue.must_wait(made, each.name, rule, False):
                        each.builds, each.began = True, now[0]
            worst = max(worst, now[0] - latest)
        finally:
            queue.time.time = real
    check(worst <= 5, f"However many pass, all have ended at the latest moment that was there before: {worst:.0f} s after it, looking every 5 s")


def disturbed() -> None:
    """A program without a turn that the settings name. It is a real one, found by its command line."""
    settings = queue.understand("[turns.game]\nseconds = 0\ngive_up = 0.05\ndisturbs = ['(?i)^python.*draws_without_a_turn']")
    kept = {name: getattr(queue, name) for name in ("lacks", "turn_folder", "settings_of_main", "is_wanted_elsewhere", "lack_of_memory")}
    queue.lacks = queue.lack_of_memory = lambda *_: None
    queue.turn_folder, queue.settings_of_main, queue.is_wanted_elsewhere = lambda *_: WORK / "disturbed", lambda: settings, lambda _: False
    said, other = [], subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "draws_without_a_turn"], **QUIET)

    def ask():
        try:
            queue.wait_for_turn("game", settings, "one", 0, lambda: False, said.append, 1, True).close()
            return "measured"
        except queue.NotAlone as why:
            return str(why)
    try:
        why = ask()
        check("without a turn" in why, f"Beside a program that the settings name nothing is measured: {why}")
        check(not list((WORK / "disturbed").glob("*-*")), "and nobody waits for it any more")
        other.kill()
        other.wait()
        check(ask() == "measured", "Once that has ended it is")
    finally:
        other.kill()
        for name, value in kept.items():
            setattr(queue, name, value)


class Program:
    """One that asks for a turn in a line of its own, and what it has said so far."""

    def __init__(self, place: str, who: str, seconds: float, *options: str, program: Path = ROOT) -> None:
        self.file = WORK / f"said_{place}_{who}.txt"
        words = ["turn", "game", "--as", who, "--card-gb", "2", *options, "--", sys.executable, "-c", f"import time; print('RUNS', flush=True); time.sleep({seconds}); print('ENDED', flush=True)"]
        with open(self.file, "wb") as out:
            self.process = subprocess.Popen([sys.executable, "-c", PROGRAM.format(folder=program), *words], stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=GAMES,
                                            **QUIET, env=CLEAN | {"LOCALAPPDATA": str(WORK / place), "XDG_CACHE_HOME": str(WORK / place)})

    def said(self) -> str:
        return self.file.read_text("utf-8", "replace")

    def says(self, word: str, seconds: float = 25) -> bool:
        end = time.monotonic() + seconds
        while word not in self.said():
            if time.monotonic() > end or self.process.poll() is not None and word not in self.said():
                return False
            time.sleep(0.1)
        return True

    def end(self) -> None:
        self.process.kill()
        self.process.wait()


def real_programs() -> None:
    place = "real"
    game = Program(place, "first", 12, "--minutes", "2")
    check(game.says("RUNS"), "A game runs")
    one = Program(place, "measures", 5, "--alone", "--minutes", "1")
    check(one.says("measures alone"), "A measurement waits for it, and says so")
    long, short = Program(place, "long", 0, "--minutes", "5"), Program(place, "short", 1, "--minutes", "1")
    check(short.says("ENDED"), "A short one passes")
    check("RUNS" not in long.said() and "RUNS" not in one.said() and "ENDED" not in game.said(), "a long one does not, and the measurement still waits")
    check(one.says("RUNS") and "ENDED" in game.said(), "It begins when the game has ended")
    late = Program(place, "late", 0, "--minutes", "0.1")
    time.sleep(3)
    check("RUNS" not in long.said() + late.said(), "Nobody begins beside it")
    one.end()
    check(long.says("ENDED") and late.says("ENDED"), "It is killed: the others go on")
    for each in (game, long, short, late):
        each.process.wait(20)
    check(not list((WORK / place).glob("*/turns/game/*-*")), "and no ticket is left")


def beside_an_old_copy(commit: str) -> None:
    place, folder = f"old_{commit}", WORK / commit
    folder.mkdir()
    said = subprocess.run(["git", "show", f"{commit}:ouroboros.py"], cwd=ROOT, capture_output=True, check=True, **QUIET).stdout
    (folder / "ouroboros.py").write_bytes(said)
    old = f"A copy from {OLD[commit]}"
    game = Program(place, "first", 9, "--minutes", "2", program=folder)
    check(game.says("RUNS"), f"{old} runs a game")
    one = Program(place, "measures", 5, "--alone", "--minutes", "1")
    check(one.says("measures alone"), "A measurement waits for it")
    # Its game does not say how long it may take, so not even a new one passes.
    late, new = Program(place, "late", 0, "--minutes", "0.1", program=folder), Program(place, "new", 0, "--minutes", "0.1")
    check(one.says("RUNS") and "ENDED" in game.said() and "RUNS" not in late.said() + new.said(), "Nobody passes it, old or new")
    time.sleep(3)
    check("RUNS" not in late.said() + new.said(), f"{old} does not begin beside a measurement")
    check(one.says("ENDED") and late.says("ENDED") and new.says("ENDED"), "and goes on after it")


def make_games() -> None:
    GAMES.mkdir()
    (GAMES / "ouroboros.toml").write_text("[turns.game]\nat_most = 4\nbig_gb = 6\n", "utf-8")
    for words in (("init", "-q", "-b", "main"), ("add", "-A"), ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Start")):
        subprocess.run(["git", *words], cwd=GAMES, check=True, capture_output=True, **QUIET)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        make_games()
        rule_for_one_moment()
        who_goes_first()
        chain()
        disturbed()
        with ThreadPoolExecutor(4) as pool:
            for part in [pool.submit(real_programs), pool.submit(by_its_files), *(pool.submit(beside_an_old_copy, commit) for commit in OLD)]:
                part.result()
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    print(f"{failed} FAILED" if failed else "MEASURING PASSED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
