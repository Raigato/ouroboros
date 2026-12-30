"""Whether check_private.py finds what it has to, in a repository of its own that has one of everything.

    python tests/check_the_check.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
failed = 0


def git(*arguments, **more):
    subprocess.run(["git", *arguments], cwd=top, check=True, capture_output=True, env={**os.environ, **more}, **QUIET)


def ask(*wanted, what):
    global failed
    answer = subprocess.run([sys.executable, str(HERE / "check_private.py"), str(top)], capture_output=True, encoding="utf-8", env={**os.environ, "OUROBOROS_PRIVATE_WORDS": str(words)}, **QUIET)
    said = answer.stdout + answer.stderr
    good = answer.returncode == bool(wanted) and all(each in said for each in wanted) and "zebrafish" not in said.lower()
    failed += not good
    print(f"{'ok' if good else 'FAILED':<7} {what}" + ("" if good else f"\n{said}"))


def commit(message="More", **more):
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", message, **more)


work = Path(tempfile.mkdtemp(prefix="ouroboros-check-"))
top, words = work / "project", work / "words"
words.write_text("# mine\nZebrafish\n=ape\n", "utf-8")
try:
    top.mkdir()
    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    (top / "a.txt").write_text("grapes, tape, /home/you/x, git@example.com, me@example.org, v1@1.2.3\n", "utf-8")
    commit("Start")
    ask(what="Nothing in a clean project")
    secret = "C:" + "\\Users\\" + "somebody\\x"
    for name, content, wanted in (("path.txt", secret, "a home folder"), ("slash.txt", secret.replace("\\", "/"), "a home folder"), ("json.txt", secret.replace("\\", "\\\\"), "a home folder"),
                                  ("mail.txt", "x.y" + "@" + "mail.com", "a mail address"), ("word.txt", "myZEBRAFISHes", "a private word"),
                                  ("whole.txt", "an Ape.", "a private word"), ("key.txt", "ghp" + "_" + "a1" * 18, "a key")):
        (top / name).write_text(content, "utf-8")
        ask(f"{name}:1: {wanted}", what=f"A file that is not committed yet: {name}")
        (top / name).unlink()
    text = b"Comment\0\0" + zlib.compress(b"made by zebrafish")
    (top / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + len(text).to_bytes(4) + b"zTXt" + text + b"\0\0\0\0")
    ask("p.png:1: a private word", what="A packed text in a picture")
    (top / "p.png").unlink()
    (top / "wide.bin").write_bytes("a zebrafish".encode("utf-16-le"))
    ask("wide.bin:1: a private word", what="Wide letters in a program")
    (top / "wide.bin").unlink()
    (top / "gone.txt").write_text("zebrafish", "utf-8")
    commit()
    (top / "gone.txt").unlink()
    commit()
    ask("gone.txt:1: a private word", what="A file that is only in the history")
    git("reset", "-q", "--hard", "HEAD~2")
    ask(what="What no branch reaches is not published")
    commit("By a zebrafish")
    ask("commit ", what="A message")
    git("reset", "-q", "--hard", "HEAD~1")
    commit("Fine", GIT_COMMITTER_NAME="Zebrafish")
    ask("commit ", what="Whoever committed")
    git("reset", "-q", "--hard", "HEAD~1")
    git("branch", "zebrafish/x")
    ask("the name of a branch", what="The name of a branch")
    git("branch", "-D", "zebrafish/x")
    git("tag", "-a", "v1", "-m", "zebrafish")
    ask("a tag", what="The message of a tag")
finally:
    shutil.rmtree(work, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))
print(f"{failed} failed" if failed else "all right")
sys.exit(bool(failed))
