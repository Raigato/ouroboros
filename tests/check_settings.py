"""Checks how settings are understood, and which paths a pattern means.

    python tests/check_settings.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
import ouroboros
from project import SETTINGS

failed = 0


def check(good, what):
    global failed
    failed += not good
    print(f"{'ok' if good else 'FAILED':<7} {what}")


def refused(content, words, what):
    try:
        ouroboros.understand(content)
    except ouroboros.Wrong as problem:
        check(words in str(problem) and "ouroboros.toml" in str(problem), f"{what}: {problem}")
    else:
        check(False, f"{what}: taken as right")


def fits(pattern, *names):
    return [name for name in names if ouroboros.fits([pattern])(name)]


empty = ouroboros.understand("")
check(empty.build is None and empty.test == [] and empty.at_once == 4 and empty.builds.always == 2 and empty.builds.big.free_gb == 16, "Without anything the usual values count")
short = ouroboros.understand('build = "make"\ntest = "make test"\n')
check(short.build.run == "make" and short.build.minutes == 60 and short.test[0].run == "make test", "A command alone is enough")
check([one.name for one in ouroboros.understand('test = ["make lint", "make test"]').test] == ["make lint", "make test"], "And several of them")
whole = ouroboros.understand(SETTINGS)
check(whole.written == ["docs/pictures.csv", "made/looks.json", "made/numbers.json"] and whole.test[1].groups["tools"] == ["Tools.Commands", "Tools.Runs"], "The long form")
some = ouroboros.understand("[builds]\nalways = 1\nbig = { load = 50 }")
check(some.builds.always == 1 and some.builds.big.load == 50 and some.builds.big.free_gb == 16 and some.builds.at_most == 4, "What is left out of a table has its usual value")
check(ouroboros.understand((ROOT / "ouroboros.toml").read_text("utf-8")).test, "The settings of this project itself")
for example in sorted((ROOT / "docs").glob("*.md")) + sorted(ROOT.glob("*.md")) + sorted((ROOT / "skills").rglob("*.md")):
    for part in example.read_text("utf-8").split("```toml\n")[1:]:
        try:
            ouroboros.understand(part.split("```")[0])
            check(True, f"An example in {example.relative_to(ROOT).as_posix()}")
        except ouroboros.Wrong as problem:
            check(False, f"An example in {example.relative_to(ROOT).as_posix()}: {problem}")

SKILL = ROOT / "skills/ouroboros-setup"
for own, copy in (("ouroboros.py", "assets/ouroboros.py"), ("docs/settings.md", "references/settings.md")):
    check((ROOT / own).read_bytes() == (SKILL / copy).read_bytes(), f"The skill has the same {own}: else copy it to {SKILL.name}/{copy}")
_, head, body = (SKILL / "SKILL.md").read_text("utf-8").split("---\n", 2)
fields = dict(line.split(": ", 1) for line in head.splitlines())
check(fields["name"] == SKILL.name and set(fields) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
      and len(fields["description"]) <= 1024 and len(fields["compatibility"]) <= 500 and not any(": " in value for value in fields.values())
      and len(body.splitlines()) < 500, "The head of the skill is as agentskills.io says")

refused("biuld = 'make'", "biuld is no setting", "A typing error")
refused("[build]\ninputs = ['a']", "build.run is missing", "What has to be there")
refused("[[test]]\nrun = 'a'\nminutes = 'ten'", "test[1].minutes has to be a number", "A text for a number")
refused("[[test]]\nrun = 'a'\nfailed = '('", "no regular expression", "A broken pattern")
refused("[[test]]\nrun = 'a'\nfailed = 'x'", "round brackets", "A pattern that says no name")
refused("[[test]]\nrun = 'a'\nlisted = '(x)'", "belong together", "Half of a pair")
refused("[[test]]\nrun = 'a'\n[test.groups]\na = ['x']", "{tests}", "Groups that the command does not know")
refused("[[test]]\nrun = 'a'\n[[test]]\nrun = 'b'", "same name", "Two tests of one name")
refused("[turns.game]\nat_most_big = 1", "needs big_gb", "How many big ones, but not what is big")
refused("[turns.game]\npass_big = 0", "needs big_gb", "How long a big one may be passed, but not what is big")
refused("main = ", "cannot be read", "No TOML")
refused("build = []", "build.run", "An empty command")

check(fits("docs/", "docs/a.md", "docs/a/b.png", "docs.md", "my/docs/a.md") == ["docs/a.md", "docs/a/b.png"], "docs/ is all below it")
check(fits("docs/**/*.md", "docs/a.md", "docs/a/b.md", "docs/a.png") == ["docs/a.md", "docs/a/b.md"], "docs/**/*.md in every depth")
check(fits("*.md", "a.md", "docs/a.md") == ["a.md"], "*.md only at the top")
check(fits("**/*.md", "a.md", "docs/a.md", "a.mdx") == ["a.md", "docs/a.md"], "**/*.md everywhere")
check(fits("a.b", "a.b", "axb") == ["a.b"], "A dot is a dot")
print(f"{failed} failed" if failed else "all right")
sys.exit(bool(failed))
