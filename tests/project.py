"""A small project of its own for each case of the tests, below a temporary folder, with a main checkout and workers. Its programs are
stand-ins: a test fails if data/ has a file named broken, a build if source/ has one, and the generated files are made from data/ and
pictures/. The queue is the real one. No other project is ever touched."""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
NUMBERS, LISTED, LOOKS = "made/numbers.json", "docs/pictures.csv", "made/looks.json"
SETTINGS = r'''main = "main"
no_build = ["docs/**/*.md", "README.md"]
no_title = ["docs/", "tests/"]

[build]
run = ["python", "tools/build.py"]
inputs = ["source"]
show = '\berror\b'

[[generated]]
files = ["docs/pictures.csv", "made/looks.json"]
run = ["python", "tools/list.py"]

[[generated]]
files = ["made/numbers.json"]
run = ["python", "tools/numbers.py"]
after_build = true
inputs = ["data", "source"]

[[test]]
name = "docs"
run = ["python", "tools/pages.py"]
fault = "the docs are wrong"
always = true
beside = true

[[test]]
name = "game"
run = ["python", "tools/test.py", "{tests}", "{name}"]
log = "saved/{name}.log"
join = "+"
alone = ["Rules", "Tools", "New"]
done = 'Completed'
all = 'Found (\d+) tests'
listed = "^there: (.+)$"
ran = '^(?:good|FAILED) (.+)$'
failed = '^FAILED (.+)$'
show = '^FAILED'

[test.groups]
rules = ["Rules"]
tools = ["Tools.Commands", "Tools.Runs"]

[builds]
gap = 0.2
'''
STAND_INS = {
    "ouroboros.toml": SETTINGS,
    "tools/pages.py": 'import pathlib, sys\nbad = pathlib.Path("docs/wrong.md").exists()\nprint("docs/wrong.md: dead link: x" if bad else "1 pages")\nsys.exit(bad)\n',
    "tools/list.py": '''import pathlib
names = sorted(f.name for f in pathlib.Path("pictures").iterdir())
pathlib.Path("docs/pictures.csv").write_text("".join(f"{n},old\\n" for n in names), newline="\\n")
pathlib.Path("made/looks.json").write_text("".join(f"{n}\\n" for n in names), newline="\\n")
''',
    "tools/numbers.py": '''import hashlib, pathlib
files = sorted(f for f in pathlib.Path("data").glob("*.txt"))
pathlib.Path("made/numbers.json").write_text("".join(f"{f.name} {hashlib.md5(f.read_bytes().replace(bytes([13]), b'')).hexdigest()}\\n" for f in files), newline="\\n")
''',
    "tools/build.py": '''import pathlib, sys, time
pathlib.Path("saved").mkdir(exist_ok=True)
with open("saved/builds.txt", "a") as file: file.write("x\\n")
if pathlib.Path("source/slow").exists(): time.sleep(4)
if pathlib.Path("source/broken").exists(): sys.exit("x.c(1): error 1: broken")
''',
    # New.Late is in no group, as the settings do not know it yet.
    "tools/test.py": '''import pathlib, sys
there = ["Rules.One", "Tools.Commands", "Tools.Runs.a", "New.Late"]
mine = [name for name in there if name.startswith(tuple(sys.argv[1].split("+")))]
bad = pathlib.Path("data/broken").exists()
pathlib.Path("saved").mkdir(exist_ok=True)
with open("saved/runs.txt", "a") as file: file.write(sys.argv[1] + "\\n")
pathlib.Path(f"saved/{sys.argv[2]}.log").write_text("".join(f"there: {name}\\n" for name in there) + f"Found {len(mine)} tests\\n" + "Completed\\n" * len(mine))
for name in mine: print("FAILED" if bad and name == "Rules.One" else "good", name)
sys.exit(bad and "Rules.One" in mine)
''',
    ".gitignore": "/saved/\n__pycache__/\n",
    ".gitattributes": "* text=auto\n",
    "source/a.c": "a\n", "data/one.txt": "1\n2\n3\n", "docs/page.md": "page\n", "pictures/first.png": "p\n",
}


class Project:
    def __init__(self, folder, files=STAND_INS, program="tools/ouroboros.py"):
        self.folder, self.main, self.program = folder, folder / "game", program
        self.cache = folder / "local"
        self.environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_") and name != "OUROBOROS_TURN"} | {
            "LOCALAPPDATA": str(self.cache), "XDG_CACHE_HOME": str(self.cache)}
        self.main.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write(self.main, files)
        (self.main / program).parent.mkdir(parents=True, exist_ok=True)
        (self.main / program).write_bytes((ROOT / "ouroboros.py").read_bytes())
        self.renew(self.main)
        self.commit(self.main, "Start")
        self.home = self.main / ".git/ouroboros"
        self.tickets = self.cache / "ouroboros/builds"

    def git(self, *arguments, at=None, good=True):
        answer = subprocess.run(["git", *arguments], cwd=at or self.main, env=self.environment, capture_output=True, encoding="utf-8", **QUIET)
        assert not good or answer.returncode == 0, f"git {arguments}: {answer.stderr}{answer.stdout}"
        return answer.stdout.strip()

    def queue(self, *arguments, at=None):
        answer = subprocess.run([sys.executable, str(self.main / self.program), *arguments], cwd=at or self.main, env=self.environment,
                                capture_output=True, encoding="utf-8", timeout=150, **QUIET)
        return answer.returncode, answer.stdout + answer.stderr

    def start(self, *arguments, at=None, **options):
        return subprocess.Popen([sys.executable, str(self.main / self.program), *arguments], cwd=at or self.main, env=self.environment,
                                **{"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **QUIET, **options})

    def write(self, folder, files):
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, "utf-8", newline="\n")

    def renew(self, folder):
        for program in ("tools/list.py", "tools/numbers.py"):
            if (folder / program).exists():
                (folder / "made").mkdir(exist_ok=True)
                subprocess.run([sys.executable, program], cwd=folder, check=True, **QUIET)

    def commit(self, folder, message):
        self.git("add", "-A", at=folder)
        self.git("commit", "-q", "-m", message, at=folder)

    def worker(self, name, files, renew=True, base="main"):
        folder = self.folder / name
        self.git("worktree", "add", "-q", "-b", name, str(folder), base)
        self.more(folder, files, f"Work of {name}", renew)
        return folder

    def more(self, folder, files, message, renew=True):
        self.write(folder, files)
        if renew:
            self.renew(folder)
        self.commit(folder, message)

    def text(self, name, at="main"):
        return self.git("show", f"{at}:{name}")

    def status(self):
        for _ in range(50):
            try:
                return json.loads((self.home / "status.json").read_text("utf-8"))
            except PermissionError:
                time.sleep(0.02)
        raise AssertionError("status.json cannot be read")

    def log(self):
        file = self.home / "runner.log"
        return file.read_text("utf-8") if file.exists() else ""

    def builds(self):
        """How often the queue has built."""
        return sum(len(file.read_text().splitlines()) for file in (self.cache / "ouroboros").glob("game-????????/saved/builds.txt"))

    def until(self, what, seconds=90):
        end = time.time() + seconds
        while not what():
            assert time.time() < end, f"waited in vain. {self.log()[-1500:]}"
            time.sleep(0.05)

    def runner(self):
        """The process that works through this queue."""
        mine = re.escape(str(self.main / self.program))
        if os.name != "nt":
            said = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True).stdout
            return [int(line.split()[0]) for line in said.splitlines() if re.search(mine + " run$", line)]
        said = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                               "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }"], capture_output=True, text=True, **QUIET).stdout
        return [int(line.split()[0]) for line in said.splitlines() if re.search(mine + r'"? run\s*$', line)]

    def is_right(self):
        """What is true after everything: main is one line, the checkout is main, and generated files fit."""
        assert not self.git("rev-list", "--merges", "main"), "a merge commit on main"
        assert not self.git("status", "--porcelain", "--untracked-files=no"), "the main checkout is not as main"
        there = self.folder / "look"
        self.git("worktree", "add", "-q", "--detach", str(there), "main")
        self.renew(there)
        self.git("add", "-A", at=there)     # git calls a file changed as long as only its line ends differ
        assert not self.git("diff", "--cached", "--name-only", at=there), "a generated file does not fit"
        assert not (there / "data/broken").exists() and not (there / "source/broken").exists(), "main is red"


def kill(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/f", "/pid", str(process)], capture_output=True, **QUIET)
    else:
        os.kill(process, 9)


def play(case, top):
    start, project = time.time(), None
    try:
        project = Project(top / case.__name__, **getattr(case, "project", {}))
        case(project)
        if project.log():
            project.until(lambda: "the queue ends" in project.log().splitlines()[-1])
            project.is_right()
        problem = None
    except Exception:
        problem = traceback.format_exc() + (f"\n{project.log()[-3000:]}" if project else "")
    return case.__name__.replace("_", " "), problem, time.time() - start


def play_all(cases, at_once=4):
    """All of them, or those whose names have one of the words of the command line."""
    cases = [case for case in cases if len(sys.argv) < 2 or any(word in case.__name__ for word in sys.argv[1:])]
    top = Path(tempfile.mkdtemp(prefix="ouroboros-")).resolve()
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(at_once) as pool:
        for name, problem, seconds in pool.map(lambda case: play(case, top), cases):
            bad += problem is not None
            print(f"{'FAILED' if problem else 'ok':<7} {name}, {seconds:.0f} s" + (f"\n{problem}" if problem else ""), flush=True)
    if bad:
        print(f"The projects are left in {top}")
    else:
        shutil.rmtree(top, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))
    print(f"{len(cases)} cases, {bad} failed")
    return 1 if bad else 0
