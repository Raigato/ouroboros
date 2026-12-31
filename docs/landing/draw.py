"""Draws the pictures of a landing for the README, each for light and dark: python docs/landing/draw.py

They are 400 wide, so that they can be read on a phone, and two fit beside each other on a wide page."""

from pathlib import Path

LIGHT = dict(text="#1f2328", soft="#59636e", card="#f6f8fa", edge="#afb8c1", line="#818b98", inverse="#ffffff", good="#1a7f37", bad="#cf222e")
DARK = dict(text="#f0f6fc", soft="#9198a1", card="#151b23", edge="#3d444d", line="#7d8590", inverse="#0d1117", good="#3fb950", bad="#f85149")
STYLE = """text{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif;font-size:13px;fill:{soft}}}
.head{{font-size:14px;font-weight:600;fill:{text}}}.box,.ask{{fill:{card};stroke:{edge};stroke-width:1.5}}.ask{{stroke:{line}}}
.good,.bad{{fill:{card};stroke:{good};stroke-width:2.5}}.bad{{stroke:{bad}}}.way{{fill:none;stroke:{line};stroke-width:1.8}}.tip{{fill:{line}}}
.link{{stroke:{line};stroke-width:3}}.off{{stroke:{bad};stroke-dasharray:5 5}}.dot{{fill:{card};stroke:{text};stroke-width:2.5}}.dot.off{{stroke:{bad}}}
.A{{fill:#1f6feb}}.B{{fill:#9a6700}}.C{{fill:#8250df}}.name{{font-size:14px;font-weight:600;fill:{text}}}.on{{fill:#ffffff}}.out{{fill:{bad}}}
.tag{{fill:{text}}}.tagged{{font-weight:600;fill:{inverse}}}.ring{{fill:none;stroke:{good};stroke-width:3}}"""


def text(x, y, said, kind="", at="start"):
    return f'<text x="{x}" y="{y}" class="{kind}" text-anchor="{at}">{said}</text>\n'


def box(x, y, width, height, lines, kind="box"):
    first = y + height / 2 - (len(lines) - 1) * 9 + 5
    return f'<rect x="{x - width / 2}" y="{y}" width="{width}" height="{height}" rx="8" class="{kind}"/>\n' + \
        "".join(text(x, first + i * 18, line, "" if i else "head", "middle") for i, line in enumerate(lines))


def ask(x, y, width, height, question):
    points = f"{x},{y} {x + width / 2},{y + height / 2} {x},{y + height} {x - width / 2},{y + height / 2}"
    return f'<polygon points="{points}" class="ask"/>\n' + text(x, y + height / 2 + 5, question, "head", "middle")


def way(points):
    return f'<polyline points="{points}" class="way" marker-end="url(#tip)"/>\n'


def link(x1, y1, x2, y2, kind=""):
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="link {kind}"/>\n'


def dot(x, y, name="", kind="dot"):
    label = "out" if "off" in kind else "" if kind == "dot" else "on"
    return f'<circle cx="{x}" cy="{y}" r="17" class="{kind}"/>\n' + (text(x, y + 5, name, f"name {label}", "middle") if name else "")


def main_at(x, y):
    return f'<rect x="{x - 25}" y="{y - 13}" width="50" height="24" rx="12" class="tag"/>\n' + text(x, y + 4, "main", "tagged", "middle")


def flow():
    left, right = 102, 294
    return "".join((
        box(left, 8, 188, 66, ["A, B and C wait", "in the order", "they were handed in"]), way(f"{left},74 {left},100"),
        box(left, 100, 188, 52, ["Link copies onto main", "main → A → B → C"]), way(f"{left},152 {left},180"),
        ask(left, 180, 188, 72, "Does one collide?"), way(f"{left},252 {left},288"), text(left + 10, 273, "no"),
        way(f"{left + 94},216 {right - 82},216"), text(left + 74, 200, "yes"),
        box(right, 172, 164, 88, ["It is left out", "first in the chain: out", "behind another:", "tried next round"]),
        way(f"264,260 264,321 {left + 94},321"), text(274, 312, "the others go on"),
        box(left, 288, 188, 66, ["Build once, test once", "only the last link,", "which has all in it"]), way(f"{left},354 {left},382"),
        ask(left, 382, 188, 72, "All good?"), way(f"{left},454 {left},490"), text(left + 10, 475, "yes"),
        way(f"{left + 94},418 {right - 82},418"), text(left + 74, 402, "no"),
        ask(right, 382, 164, 72, "More than one?"), way(f"{right},454 {right},490"), text(right + 10, 475, "no"),
        way(f"{right + 82},418 390,418 390,126 {left + 94},126"), text(382, 364, "yes: in two halves", at="end"),
        text(382, 98, "each half starts again,", at="end"), text(382, 116, "one after the other", at="end"),
        box(left, 490, 188, 70, ["main moves to the end", "all in the chain land", "in one step"], "good"),
        box(right, 490, 164, 70, ["That branch is out", "with reason and log,", "main does not move"], "bad"))), 568


def links():
    old, before, at = 24, 90, 156
    first = "".join((
        text(8, 20, "1. Handed in", "head"), text(8, 39, "Each hangs on the main it began from."),
        link(old, 130, at, 130), link(at, 130, 236, 76), link(at, 130, 236, 124), link(before, 130, 236, 178),
        dot(old, 130), dot(before, 130), dot(at, 130, "M"), dot(236, 76, "A", "A"), dot(236, 124, "B", "B"), dot(236, 178, "C", "C"), main_at(at - 6, 94),
        text(262, 81, "1st, began at M"), text(262, 129, "2nd, began at M"), text(262, 183, "3rd, began before M")))

    def chain(y):
        return link(24, y, 348, y) + dot(24, y) + dot(90, y, "M") + dot(176, y, "A′", "A") + dot(262, y, "B′", "B") + dot(348, y, "C′", "C")

    second = "".join((
        text(8, 240, "2. Linked into one chain", "head"), text(8, 259, "Copies, each on top of the one before. main"), text(8, 277, "and the branches themselves stay as they are."),
        chain(322), main_at(90, 362), f'<circle cx="348" cy="322" r="24" class="ring"/>\n',
        text(392, 366, "built and tested once, here:", at="end"), text(392, 384, "M + A + B + C", at="end")))
    third = "".join((
        text(8, 440, "3. Landed", "head"), text(8, 459, "main moves along the chain in one step."), chain(502), main_at(348, 542)))
    return first + second + third, 568


def split():
    return "".join((
        box(200, 8, 170, 50, ["1 · A + B + C", "not good"], "bad"), way("165,58 110,92"), way("235,58 290,92"),
        box(94, 92, 170, 50, ["2 · A", "good, lands"], "good"), box(300, 92, 170, 50, ["3 · B + C, on A", "not good"], "bad"),
        way("270,142 215,176"), way("325,142 334,176"),
        box(192, 176, 126, 50, ["4 · B, on A", "not good, out"], "bad"), box(330, 176, 126, 50, ["5 · C, on A", "good, lands"], "good"),
        text(8, 268, "The links afterwards", "head"), link(24, 306, 348, 306), link(176, 306, 236, 362, "off"),
        dot(24, 306), dot(90, 306, "M"), dot(176, 306, "A′", "A"), dot(348, 306, "C′", "C"), dot(236, 362, "B", "dot off"), main_at(348, 346),
        text(262, 372, "out, with the"), text(262, 390, "reason and a log"))), 400


for name, (drawn, height) in dict(flow=flow(), links=links(), split=split()).items():
    for scheme, colors in dict(light=LIGHT, dark=DARK).items():
        Path(__file__).with_name(f"{name}-{scheme}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="{height}" viewBox="0 0 400 {height}">\n<style>{STYLE.format(**colors)}</style>\n'
            '<defs><marker id="tip" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" class="tip"/></marker></defs>\n'
            f"{drawn}</svg>\n", "utf-8", newline="\n")
