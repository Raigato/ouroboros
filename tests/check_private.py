"""Searches every file and the whole history for things that do not belong in public: paths of somebody's home folder, mail addresses,
computer and user names, keys, and words that only you know.

    python tests/check_private.py [folder]      this repository, or another one

Your own words stand in a file that is never part of the repository, one on a line, # for a remark: .git/private-words, or where
OUROBOROS_PRIVATE_WORDS says. A word counts wherever it stands, in small or capital letters; with = before it only as a whole word.
Read are the files of the folder as they are, every version of every file that a branch, a tag or the stash can reach, the messages,
names and addresses of the commits and tags, the names of branches, and the texts inside of pictures. What it finds is shown without the
word itself, so that a log of it can be shown."""
import getpass
import os
import re
import socket
import subprocess
import sys
import zlib
from pathlib import Path

PATTERNS = {
    "a home folder": r"(?i)(?:[a-z]:|/[a-z])?[\\/]+(?:users|home)[\\/]+(?!you\b|name\b|runner\b|<|\$|\*|\{)[\w.-]+",
    "a mail address": r"[\w.+-]+@(?!example\.|[\w-]+\.example\b|v?\d)[\w-]+(?:\.[\w-]+)*\.(?!invalid\b|git\b|mjs\b|js\b|test\b|example\b)[a-z]{2,}\b",
    "a key": r"-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bsk-[\w-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bxox[abpr]-[\w-]{10,}",
    "an address in a home network": r"\b(?:192\.168|10\.\d{1,3})\.\d{1,3}\.\d{1,3}\b",
}
ALLOWED = {"noreply@example.invalid", "noreply@github.com"}
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def git(folder, *arguments, given=None):
    return subprocess.run(["git", *arguments], cwd=folder, input=given, capture_output=True, check=True, **QUIET).stdout


def own_words(folder):
    """What this computer and git know about you, and the words of your file."""
    found = {"=" + name for name in (getpass.getuser(), socket.gethostname(), Path.home().name) if len(name) > 2}
    for key in ("user.name", "user.email"):     # of the computer, not of this repository, which may have public ones
        said = subprocess.run(["git", "config", "--global", key], capture_output=True, encoding="utf-8", **QUIET).stdout.strip()
        found |= {"=" + said} if said else set()
    # The account that the project is published from is public by that.
    address = subprocess.run(["git", "config", "remote.origin.url"], cwd=folder, capture_output=True, encoding="utf-8", **QUIET).stdout.strip()
    account = re.search(r"github\.com[:/]([\w-]+)/", address)
    found -= {each for each in found if account and each[1:].lower() == account[1].lower()}
    file = Path(os.environ.get("OUROBOROS_PRIVATE_WORDS") or git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip() + "/private-words")
    listed = [line.strip() for line in file.read_text("utf-8").splitlines()] if file.exists() else []
    return found | {line for line in listed if line and not line.startswith("#")}, len([line for line in listed if line and not line.startswith("#")]), file


def as_patterns(words):
    general = [(what, re.compile(pattern)) for what, pattern in PATTERNS.items()]
    return general + [("a private word", re.compile(rf"(?i)(?<![^\W_]){re.escape(word[1:])}(?![^\W_])" if word.startswith("=") else rf"(?i){re.escape(word)}")) for word in sorted(words)]


def texts_in(content):
    """The text of a file. Of a picture also the packed texts, and of anything else the bytes, once as they are and once as UTF-16."""
    yield content.decode("utf-8", "replace")
    if content.startswith(b"\x89PNG"):
        place = 8
        while place + 8 <= len(content):
            size, kind = int.from_bytes(content[place:place + 4]), content[place + 4:place + 8]
            if kind in (b"zTXt", b"iTXt"):
                chunk = content[place + 8:place + 8 + size]
                for start in range(min(300, size)):     # the packed part begins somewhere behind the name of the text
                    try:
                        yield zlib.decompress(chunk[start:]).decode("utf-8", "replace")
                    except zlib.error:
                        pass
            place += size + 12
    elif b"\0" in content[:1000]:
        yield content.decode("utf-16-le", "replace")


def search(where, content, patterns, found):
    for text in texts_in(content):
        for what, pattern in patterns:
            for hit in pattern.finditer(text):
                if hit[0].lower() not in ALLOWED and not hit[0].lower().endswith("@users.noreply.github.com"):
                    found.add((where, text.count("\n", 0, hit.start()) + 1, what))


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
    words, listed, file = own_words(folder)
    patterns, found, files = as_patterns(words), set(), 0
    # The files as they are, also those not yet in git, but not what git ignores.
    for name in filter(None, git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8", "replace").split("\0")):
        search("the name of a file", name.encode(), patterns, found)
        if (folder / name).is_file():
            search(name, (folder / name).read_bytes(), patterns, found)
            files += 1
    # Everything that was ever committed: files, folders with their names, commits and tags with names, addresses and messages.
    listed_objects = [line.split(" ", 1) for line in git(folder, "rev-list", "--objects", "--all").decode("utf-8", "replace").splitlines()]
    tags = git(folder, "for-each-ref", "--format=%(objectname)", "refs/tags").decode().split()
    paths = {each[0]: each[1] if len(each) > 1 else "" for each in listed_objects} | {tag: "a tag" for tag in tags}
    answer, place = git(folder, "cat-file", "--batch", given="".join(f"{each}\n" for each in paths).encode()), 0
    while place < len(answer):
        end = answer.index(b"\n", place)
        name, kind, size = answer[place:end].decode().split()
        content = answer[end + 1:end + 1 + int(size)]
        place = end + 2 + int(size)
        if kind != "tree":      # its names come with the objects below it
            search(f"{kind} {name[:10]} {paths[name]}".strip(), content, patterns, found)
        search(f"a path in the history, {name[:10]}", paths[name].encode(), patterns, found)
    for ref in git(folder, "for-each-ref", "--format=%(refname)").decode("utf-8", "replace").splitlines():
        search("the name of a branch or tag", ref.encode(), patterns, found)
    for where, line, what in sorted(found):
        print(f"FOUND   {where}:{line}: {what}")
    commits = len([each for each in listed_objects if len(each) == 1])
    print(f"{files} files and {len(paths)} objects of the history of {commits} commits searched, with {len(PATTERNS)} patterns and {len(words)} words, {listed} of them from "
          f"{'your list' if listed else 'no list: ' + file.name + ' is not there'}. {len(found) or 'Nothing'} found.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
