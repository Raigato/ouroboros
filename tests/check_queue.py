"""Plays the cases of the landing queue in small projects of their own, side by side. A minute or two.

    python tests/check_queue.py [words]     only the cases whose names have one of the words"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from project import LISTED, LOOKS, NUMBERS, SETTINGS, kill, play_all


def result_of(p, branch):
    p.until(lambda: any(each["branch"] == branch for each in p.status()["results"]))      # written a moment after the branch is out
    return next(each for each in p.status()["results"] if each["branch"] == branch)


def two_at_once(p):
    a = p.worker("a", {"data/a.txt": "a\n", "pictures/zz.png": "x\n"})
    b = p.worker("b", {"data/b.txt": "b\n", "pictures/aa.png": "x\n"})
    both = [p.start("hand-in", name, "--wait") for name in ("a", "b")]
    assert [each.wait(120) for each in both] == [0, 0], p.log()
    assert len(p.text(NUMBERS).splitlines()) == 3 and p.text(LISTED).count("old") == 3
    assert "follow" in p.queue("wait", "a")[1]
    status = json.loads(p.queue("status", "--json")[1])
    assert "a" not in [each["branch"] for each in (status["now"] or {"branches": []})["branches"]], "it has landed, and is shown as if it still did"
    code, said = p.queue("follow", at=a)
    assert code == 0 and p.git("rev-parse", "HEAD", at=a) == p.git("rev-parse", "main"), said
    # b goes on without following: what has landed must not come back as a conflict.
    p.more(b, {"data/b.txt": "b\nmore\n"}, "More of b")
    assert p.queue("hand-in", "b", "--wait")[0] == 0, p.log()
    assert p.git("log", "--format=%s", "main").splitlines().count("Work of b") == 1


def conflict(p):
    p.worker("first", {"data/one.txt": "1\nfirst\n3\n"})
    p.worker("second", {"data/one.txt": "1\nsecond\n3\n"})
    p.worker("third", {"data/third.txt": "3\n"})
    assert p.queue("hand-in", "first", "--wait")[0] == 0, p.log()
    p.queue("hand-in", "second")
    p.queue("hand-in", "third")
    code, said = p.queue("wait", "second")
    assert code == 1 and "data/one.txt" in said and "git rebase main" in said, said
    assert NUMBERS not in said.split("Put the branch")[0], said
    assert p.queue("wait", "third")[0] == 0
    result = result_of(p, "second")
    assert (result["state"], result["step"], result["reason"]) == ("failed", "rebase", "collides in one.txt"), result


def red_among_three(p):
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.worker("good", {"data/good.txt": "g\n"})
    p.worker("red", {"data/broken": "x\n"})
    p.worker("fine", {"data/fine.txt": "f\n"})
    p.queue("hand-in", "slow")
    for name in ("good", "red", "fine"):
        p.queue("hand-in", name)
    codes = [p.queue("wait", name)[0] for name in ("slow", "good", "red", "fine")]
    assert codes == [0, 0, 1, 0], p.log()
    result = result_of(p, "red")
    assert result["step"] == "tests" and result["reason"] == "1 of 4 failed" and "Rules.One" in Path(result["log"]).read_text("utf-8"), result
    assert "in two halves" in p.log()


def what_is_shown_from_the_first_hand_in_to_the_end(p):
    """Never stopped, never empty while something waits, and why it begins again after a split."""
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.worker("good", {"data/good.txt": "g\n"})
    p.worker("red", {"data/broken": "x\n"})
    p.queue("status")
    seen, ended = [], threading.Event()

    def look():
        while not ended.is_set():
            status = p.status()
            if not seen or status != seen[-1][1]:
                seen.append((time.time(), status))
            time.sleep(0.01)
    looks = threading.Thread(target=look)
    looks.start()
    try:
        p.queue("hand-in", "slow")
        p.until(p.builds)       # so that the two others are tried together
        for name in ("good", "red"):
            p.queue("hand-in", name)
        codes = [p.queue("wait", name)[0] for name in ("slow", "good", "red")]
        p.until(lambda: len(p.status()["results"]) == 3)
    finally:
        ended.set()
        looks.join()
    assert codes == [0, 0, 1], p.log()
    seen = seen[next(place for place, (_, status) in enumerate(seen) if status["waiting"]):]
    for at, status in seen:
        sign = max(status["alive"] or 0, *(each["since"] for each in status["waiting"]), 0) if not status["now"] else status["alive"]
        assert not (status["now"] or status["waiting"]) or at - sign < 20, f"stopped: {status}"
        assert status["now"] or status["waiting"] or len(status["results"]) == 3, f"nothing to do: {status}"
    landings = [([each["branch"] for each in status["now"]["branches"]], status["now"]["split"]) for _, status in seen if status["now"]]
    why = "Not good together, now one by one"
    assert all(split is None for branches, split in landings if branches == ["slow"]), landings
    assert (["good", "red"], None) in landings and (["good"], why) in landings and (["red"], why) in landings, landings


def red_build_and_docs(p):
    p.worker("nobuild", {"source/broken": "x\n"})
    p.worker("nodocs", {"docs/wrong.md": "x\n"})
    p.queue("hand-in", "nobuild")
    p.queue("hand-in", "nodocs")
    code, said = p.queue("wait", "nobuild")
    assert code == 1 and "error 1" in said and result_of(p, "nobuild")["reason"] == "it does not build", said
    code, said = p.queue("wait", "nodocs")
    assert code == 1 and "dead link" in said and result_of(p, "nodocs")["reason"] == "the docs are wrong", said
    assert p.git("log", "--format=%s", "main") == "Start"


def crash_while_building(p):
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.queue("hand-in", "slow")
    p.until(p.builds)
    killed = p.runner()
    assert killed, "nobody at work"
    for each in killed:
        kill(each)
    before = p.git("rev-parse", "main")
    now = json.loads((p.home / "now.json").read_text("utf-8"))
    (p.home / "now.json").write_text(json.dumps(now | {"alive": now["alive"] - 100}), "utf-8")
    code, said = p.queue("status")
    assert "WAS AT   slow" in said and "NOW" not in said and ", during build. main" in said.splitlines()[1], said
    assert "IS STOPPED" in said.splitlines()[0] and "start" in said.splitlines()[0], said
    assert p.git("rev-parse", "main") == before
    code, said = p.queue("wait", "slow")
    assert code == 0, said + p.log()


def crash_while_moving(p):
    p.worker("half", {"data/one.txt": "1\nnew\n3\n", "data/new.txt": "new\n"})
    base, tip = p.git("rev-parse", "main"), p.git("rev-parse", "half")
    (p.main / "data/notes").write_text("mine", "utf-8")
    # As if git had been killed after half of the files.
    p.home.mkdir(exist_ok=True)
    (p.home / "moving.json").write_text(json.dumps({"base": base, "tip": tip, "entries": []}), "utf-8")
    p.write(p.main, {"data/one.txt": "1\nnew\n3\n", "data/new.txt": "new\n"})
    assert p.queue("hand-in", "half", "--wait")[0] == 0, p.log()
    assert (p.main / "data/notes").read_text("utf-8") == "mine"
    p.until(lambda: "the queue ends" in p.log())        # else it is still there, and nobody tidies up
    # And as if it had been killed after git was done, before anybody was told.
    old = json.loads((p.home / "history.jsonl").read_text("utf-8").splitlines()[-1])
    entry = {"branch": "told", "title": "t", "worker": None, "commit": old["commit"], "at": 1, "onto": base, "tip": old["tip"], "log": "x"}
    (p.home / "moving.json").write_text(json.dumps({"base": base, "tip": old["tip"], "entries": [entry]}), "utf-8")
    p.worker("next", {"data/next.txt": "n\n"})
    assert p.queue("hand-in", "next", "--wait")[0] == 0, p.log()
    assert p.queue("wait", "told")[0] == 0


def outdated_generated_file(p):
    folder = p.worker("forgot", {"data/a.txt": "a\n", "pictures/b.png": "b\n"}, renew=False)
    assert "a.txt" not in (folder / NUMBERS).read_text("utf-8")
    assert p.queue("hand-in", "forgot", "--wait")[0] == 0, p.log()
    assert "a.txt" in p.text(NUMBERS) and "b.png" in p.text(LISTED) and "b.png" in p.text(LOOKS)
    assert p.git("rev-list", "--count", "main") == "2", "it belongs into the last commit"


def branch_with_merges(p):
    folder = p.worker("long", {"data/one.txt": "1\nlong\n3\n"})
    p.worker("other", {"data/one.txt": "1\nother\n3\n"})
    assert p.queue("hand-in", "other", "--wait")[0] == 0, p.log()
    p.git("merge", "main", at=folder, good=False)
    p.write(folder, {"data/one.txt": "1\nother and long\n3\n"})
    p.renew(folder)
    p.commit(folder, "Merge main")
    p.more(folder, {"data/last.txt": "l\n"}, "The end of long")
    # A rebase of this one runs without a conflict, but would lose what was written into the merge.
    quiet = p.worker("quiet", {"data/quiet.txt": "q\n"}, base="main~1")
    p.git("merge", "-q", "--no-commit", "--no-ff", "main", at=quiet, good=False)
    p.write(quiet, {"docs/page.md": "page, changed in the merge\n"})
    p.renew(quiet)
    p.commit(quiet, "Merge main, with a change in it")
    code, said = p.queue("hand-in", "long", "--wait")
    assert code == 0, said + p.log()
    assert "other and long" in p.text("data/one.txt")
    message = p.git("log", "-1", "--format=%B", "main")
    assert message.startswith("The end of long") and "Work of long" in message and "Work of other" not in message, message
    code, said = p.queue("hand-in", "quiet", "--wait")
    assert code == 0, said + p.log()
    assert p.git("log", "-1", "--format=%s", "main") == "Work of quiet" == result_of(p, "quiet")["title"]
    assert "changed in the merge" in p.text("docs/page.md") and "other and long" in p.text("data/one.txt")


def files_in_the_main_checkout(p):
    p.write(p.main, {"docs/page.md": "somebody writes\n", "data/theirs.txt": "of somebody\n"})
    p.worker("inway", {"docs/page.md": "worker\n"})
    p.worker("untracked", {"data/theirs.txt": "worker\n"})
    p.worker("free", {"data/free.txt": "f\n"})
    for name in ("inway", "untracked", "free"):
        p.queue("hand-in", name)
    assert p.queue("wait", "free")[0] == 0, p.log()
    held = {each["branch"]: each["held"] for each in p.status()["waiting"]}
    assert "tried again at" in p.queue("status")[1]
    assert "docs/page.md" in held["inway"] and "data/theirs.txt" in held["untracked"], held
    assert (p.main / "docs/page.md").read_text("utf-8") == "somebody writes\n" and (p.main / "data/theirs.txt").read_text("utf-8") == "of somebody\n"
    p.git("checkout", "--", "docs/page.md")
    (p.main / "data/theirs.txt").unlink()
    p.queue("start")
    assert p.queue("wait", "inway")[0] == 0 and p.queue("wait", "untracked")[0] == 0, p.log()


def main_moves_meanwhile(p):
    p.worker("old", {"docs/old.md": "o\n"})
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.queue("hand-in", "slow")
    p.until(p.builds)
    p.git("merge", "-q", "--ff-only", "old")
    assert p.queue("wait", "slow")[0] == 0, p.log()
    assert "main moved" in p.log() and p.text("docs/old.md") == "o"


def many_starts_and_taking_out(p):
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.worker("gone", {"data/gone.txt": "g\n"})
    page = "page-with-a-name-longer-than-its-column"
    p.worker(page, {"docs/page2.md": "p\n"})
    p.queue("hand-in", "slow")
    p.until(lambda: "checks slow" in p.log())
    p.queue("hand-in", "gone")
    p.queue("hand-in", page)
    many = [p.start("run") for _ in range(6)]
    assert p.queue("take-out", "gone")[0] == 0
    now = p.status()["now"]
    assert [each["branch"] for each in now["branches"]] == ["slow"] and now["steps"][0]["name"] == "rebase", now
    assert p.queue("wait", "slow")[0] == 0 and p.queue("wait", page)[0] == 0 and p.queue("wait", "gone")[0] == 1, p.log()
    assert [each.wait(20) for each in many] == [0] * 6
    assert p.log().count("the queue starts") == 1, p.log()
    # A page needs no build and no tests, only the check that always runs.
    after = p.log().split(f"checks {page}")[1]
    assert "docs" in after and "game:" not in after and "build" not in after, after
    p.until(lambda: p.status()["now"] is None and "the queue ends" in p.log())
    said = p.queue("status")[1]
    assert "Nothing to swallow" in said and "never uploaded" in said and all(len(line) <= 80 for line in said.splitlines()), said
    assert "page-with-a-name-lo.. " + p.status()["results"][0]["tip"][:7] in said, said


def titles(p):
    """What the queue shows is what a branch brings, not its last commit."""
    folder = p.worker("run", {"docs/run.md": "r\n"}, renew=False)
    p.more(folder, {"data/run.txt": "r\n"}, "There is a new run")
    p.more(folder, {"docs/run.md": "rr\n"}, "A word about it", renew=False)
    p.worker("pages", {"docs/pages.md": "p\n"}, renew=False)
    p.worker("said", {"data/said.txt": "s\n"})
    p.queue("hand-in", "run")
    p.queue("hand-in", "pages")
    assert p.queue("hand-in", "said", "--title", "What everybody  gets")[0] == 0
    p.queue("hand-in", "said")       # it stays
    for name in ("run", "pages", "said"):
        assert p.queue("wait", name)[0] == 0, p.log()
    found = {name: result_of(p, name)["title"] for name in ("run", "pages", "said")}
    assert found == {"run": "There is a new run +2 more", "pages": "Work of pages", "said": "What everybody gets"}, found


def tests_are_counted_and_none_is_left_out(p):
    test = Path("tools/test.py").as_posix()
    slow = p.text(test).replace("import pathlib, sys", "import pathlib, sys, time") + "\n"
    slow = slow.replace('for name in mine: print(', 'time.sleep(3)\nfor name in mine: print(')
    p.worker("counted", {test: slow, "data/c.txt": "c\n"})
    p.queue("hand-in", "counted")
    p.until(lambda: ((p.status()["now"] or {}).get("tests") or {}).get("all") == 3)      # two groups, before the one that was left over
    assert p.queue("wait", "counted")[0] == 0, p.log()
    runs = sorted(next((p.cache / "ouroboros").glob("game-????????/saved/runs.txt")).read_text().splitlines())
    assert runs == ["New.Late", "Rules", "Tools.Commands+Tools.Runs"], runs


def waits_for_memory(p):
    """A landing says that it waits, and after a while it goes on. The limit is that of main: a branch cannot lift it for itself."""
    p.write(p.main, {"ouroboros.toml": SETTINGS + "\n[limit]\nfree_gb = 99999\npatience = 0.4\n"})
    p.git("commit", "-qam", "Much memory has to be free")
    p.worker("patient", {"ouroboros.toml": SETTINGS, "source/a.c": "b\n"})
    p.queue("hand-in", "patient")
    p.until(lambda: "99999 are needed" in ((p.status()["now"] or {}).get("short") or ""))
    assert "waits: memory is short" in " ".join(p.queue("status")[1].split())
    assert p.queue("wait", "patient")[0] == 0 and "it goes on all the same" in p.log(), p.log()


def settings_come_with_the_branch(p):
    """A branch is checked by its own settings, and wrong ones do not land."""
    p.worker("typo", {"ouroboros.toml": SETTINGS.replace("no_build", "nobuild")})
    p.worker("other", {"ouroboros.toml": SETTINGS.replace("tools/build.py", "tools/make.py"), "tools/make.py": "print('made another way')\n", "source/a.c": "aa\n"})
    code, said = p.queue("hand-in", "typo", "--wait")
    assert code == 1 and "nobuild is no setting" in said and result_of(p, "typo")["reason"] == "the settings are wrong", said
    assert "nobuild is no setting" in Path(result_of(p, "typo")["log"]).read_text("utf-8")
    assert p.queue("hand-in", "other", "--wait")[0] == 0, p.log()
    assert "made another way" in Path(result_of(p, "other")["log"]).read_text("utf-8") and p.builds() == 0


def busy_build_is_tried_again(p):
    """What is no fault of the branch keeps it in the queue."""
    p.worker("busy", {"ouroboros.toml": SETTINGS.replace("[build]", "[build]\nlater = 'in use'"), "source/a.c": "b\n",
                      "tools/build.py": f"import pathlib, sys\nif pathlib.Path({str(p.folder / 'use')!r}).exists(): sys.exit('the disk is in use')\n"})
    (p.folder / "use").write_text("")
    p.queue("hand-in", "busy")
    p.until(lambda: p.status()["waiting"] and p.status()["waiting"][0]["held"])
    assert "the disk is in use" in p.status()["waiting"][0]["held"], p.status()
    (p.folder / "use").unlink()
    p.queue("start")
    assert p.queue("wait", "busy")[0] == 0, p.log()


def a_shutdown_is_no_fault_of_the_branch(p):
    """A check that could not start, or was ended from outside, says nothing, also if another one has found a fault by then. Nor does a fault that is
    found while nothing can start. A program that is not there is a fault still, or nobody would ever hear of it."""
    sign, code = p.folder / "down", 0xC0000142 if os.name == "nt" else None
    ends = f"import ctypes; ctypes.windll.kernel32.ExitProcess({code})" if code else "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    p.worker("late", {"source/broken": "x\n", "tools/pages.py": f"import pathlib\nif pathlib.Path({str(sign)!r}).exists():\n    {ends}\nprint('1 pages')\n"})
    sign.write_text("")
    p.queue("hand-in", "late")
    p.until(lambda: p.status()["waiting"] and p.status()["waiting"][0]["held"])
    held = p.status()["waiting"][0]["held"]
    assert "docs says nothing about the branch" in held and ("0xC0000142" in held or not code) and not p.status()["results"], p.status()
    sign.unlink()
    p.queue("start")
    assert p.queue("wait", "late")[0] == 1 and result_of(p, "late")["reason"] == "it does not build", p.log()
    p.worker("nowhere", {"ouroboros.toml": SETTINGS.replace('["python", "tools/pages.py"]', '["no-such-program-at-all"]')})
    assert p.queue("hand-in", "nowhere", "--wait")[0] == 1 and result_of(p, "nowhere")["reason"] == "the docs are wrong", p.log()


def a_fault_while_the_computer_goes_down(p):
    """The script itself ends with 1, as its own programs were ended: the queue has to see by itself what goes on. Its copy of Windows says so here."""
    sign = p.folder / "down"
    program = p.text(p.program)
    asked = 'def goes_down():\n'
    assert asked in program
    p.write(p.main, {p.program: program.replace(asked, asked + f"    if Path({str(sign)!r}).exists():\n        return 'The computer is shutting down.'\n")})
    p.commit(p.main, "A computer that can go down")
    p.worker("script", {"source/broken": "x\n"})
    p.worker("collides", {"source/a.c": "one\n"})
    p.write(p.main, {"source/a.c": "two\n"})
    p.commit(p.main, "Two")
    sign.write_text("")
    for name in ("script", "collides"):
        p.queue("hand-in", name)
    p.until(lambda: len([each for each in p.status()["waiting"] if each["held"]]) == 2)
    assert all("shutting down" in each["held"] for each in p.status()["waiting"]) and not p.status()["results"], p.status()
    sign.unlink()
    p.queue("start")
    assert p.queue("wait", "script")[0] == 1 and p.queue("wait", "collides")[0] == 1, p.log()
    assert result_of(p, "collides")["step"] == "rebase", p.status()


def git_that_cannot_run(p):
    """The queue neither ends nor blames anybody, and lands when git is back."""
    sign, program = p.folder / "down", p.text(p.program)
    asked = "    if why := ended_from_outside(answer.returncode):"
    assert asked in program
    p.write(p.main, {p.program: program.replace(asked, f"    if Path({str(sign)!r}).exists() and NOW.get('steps'):\n        answer.returncode = next(iter(FROM_OUTSIDE))\n" + asked)})
    p.commit(p.main, "A git that can fail")
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.queue("hand-in", "slow")
    p.until(p.builds)
    sign.write_text("")
    p.until(lambda: "git could not run" in p.log() and "slow waits" in p.log())
    sign.unlink()
    assert p.runner(), "the queue has ended"
    p.queue("start")
    assert p.queue("wait", "slow")[0] == 0, p.log()


def starts_without_a_window(p):
    """As at the logon: pythonw.exe has no output. One that was cut off and is held lands, and with nothing to do nothing happens."""
    without = Path(sys.executable).with_name("pythonw.exe")
    if not without.exists():
        return
    begin = lambda: subprocess.run([without, p.main / p.program, "start"], cwd=p.main, env=p.environment, timeout=60).returncode
    assert begin() == 0 and not p.runner(), "nothing waits"
    p.worker("slow", {"source/slow": "", "data/s.txt": "s\n"})
    p.queue("hand-in", "slow")
    p.until(p.builds)
    for each in p.runner():
        kill(each)
    file = p.home / "waiting/slow.json"
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) | {"held": "why", "again": time.time() + 300}), "utf-8")
    assert begin() == 0
    p.until(lambda: not file.exists())
    assert result_of(p, "slow")["state"] == "landed", p.log()


def a_few_lines_are_enough(p):
    """A project without anything special, whose main has another name, and that begins to use the queue with this very branch."""
    p.git("branch", "-m", "trunk")
    code, said = p.queue("hand-in", "trunk")
    assert code and "no branch that can be handed in" in said, said
    folder = p.folder / "first"
    p.git("worktree", "add", "-q", "-b", "first", str(folder))
    assert p.queue("hand-in", "first")[0] == 1, "no settings, and it was handed in"
    assert p.queue("init", at=folder)[0] == 0 and 'main = "trunk"' in (folder / "ouroboros.toml").read_text("utf-8")
    python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    p.write(folder, {"ouroboros.toml": f"main = 'trunk'\nbuild = '{python} build.py'\ntest = '{python} test.py'\n[turns.film]\ntitle = 'Films'\n", ".gitignore": "/out\n",
                     "build.py": "open('out', 'w').write('1')\n", "test.py": "assert open('out').read() == '1'\nassert open('data').read() != 'bad'\n", "data": "good"})
    assert p.queue("settings", at=folder)[1].strip().splitlines()[-1].startswith("ouroboros.toml is right")
    p.write(p.folder, {"new.toml": "minutes = 5\n"})
    code, said = p.queue("settings", str(p.folder / "new.toml"))
    assert code and "belongs into a table" in said, said
    p.commit(folder, "Use the queue")
    code, said = p.queue("hand-in", "first", "--wait")
    assert code == 0 and "on trunk as" in said, said + p.log()
    p.until(lambda: json.loads((p.home / "about.json").read_text("utf-8"))["turns"] == [{"name": "film", "title": "Films", "about": None}])      # for the panel
    p.git("worktree", "add", "-q", "-b", "second", str(p.folder / "second"))
    p.more(p.folder / "second", {"data": "bad"}, "Bad data", renew=False)
    code, said = p.queue("hand-in", "second", "--wait")
    assert code == 1 and "AssertionError" in said and result_of(p, "second")["reason"].endswith("test.py failed"), said
    assert p.git("log", "--format=%s", "trunk").splitlines() == ["Use the queue", "Start"]
    p.until(lambda: "the queue ends" in p.log().splitlines()[-1])
    p.git("branch", "-m", "trunk", "main")


a_few_lines_are_enough.project = {"files": {"a": "a\n"}, "program": "ouroboros.py"}


def a_new_program_takes_over(p):
    """If a landing changes the queue's own program, the new one goes on with those who wait."""
    program = p.text(p.program) + "\n"
    p.worker("program", {p.program: program.replace('say("the queue starts")', 'say("the queue starts anew")'), "source/slow": ""})
    p.worker("behind", {"data/behind.txt": "b\n"})
    p.queue("hand-in", "program")
    p.until(p.builds)
    p.queue("hand-in", "behind")
    assert p.queue("wait", "program")[0] == 0 and p.queue("wait", "behind")[0] == 0, p.log()
    log = p.log()
    assert log.index("the queue starts anew") < log.index("behind: landed"), log


CASES = [red_among_three, what_is_shown_from_the_first_hand_in_to_the_end, crash_while_building, branch_with_merges, files_in_the_main_checkout, many_starts_and_taking_out, two_at_once, conflict, red_build_and_docs,
         crash_while_moving, outdated_generated_file, main_moves_meanwhile, titles, tests_are_counted_and_none_is_left_out, settings_come_with_the_branch,
         busy_build_is_tried_again, a_shutdown_is_no_fault_of_the_branch, a_fault_while_the_computer_goes_down, git_that_cannot_run, starts_without_a_window,
         a_few_lines_are_enough, a_new_program_takes_over, waits_for_memory]

if __name__ == "__main__":
    sys.exit(play_all(CASES))
