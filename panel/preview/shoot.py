"""Draws the states in an ordinary web page with a browser without a window, and takes pictures of them.

They are not from Orca: stub.js stands in for it, with colors close to Orca's. The panel itself is the real one.
python panel/preview/shoot.py [state ...]    The pictures go to panel/preview/pictures, but readme is docs/panel.png."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PAGE = HERE / "page.html"
HEIGHTS = {"working": 720, "waiting": 640, "failed": 720, "retry": 700, "empty": 480, "stopped": 860, "log": 480, "none": 160, "choose": 220, "list": 300, "fresh": 220, "bots": 620, "several": 700, "builds": 900, "turns": 1000, "both": 1100, "waits": 760, "measures": 680, "first": 1800, "runs": 860, "busy": 620, "readme": 1120}
BROWSERS = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
LIGHT = "--orca-background:#fff;--orca-foreground:#1c1c1c;--orca-muted-foreground:#666;--orca-secondary:#f4f4f4;--orca-accent:#eaeaea;--orca-border:#dcdcdc;--orca-ring:#777;"
DARK = "--orca-background:#1a1a1a;--orca-foreground:#ececec;--orca-muted-foreground:#a3a3a3;--orca-secondary:#2a2a2a;--orca-accent:#363636;--orca-border:#3a3a3a;--orca-ring:#999;"
ICON = """<style>body{margin:0}div{width:256px;height:256px;background:#1f2a1d;border-radius:52px;color:#86b86f;display:grid;place-items:center}
svg{width:208px}.fill,.head{fill:currentColor}.track{fill:none}.eye{fill:#1f2a1d}</style><div></div>
<script type=module>import{ring}from'../ring.mjs';document.querySelector('div').innerHTML=ring(1,true)</script>"""
BAR = """<body style='margin:0;font:12px system-ui'>""" + "".join(
    f"<div style='display:flex;gap:22px;padding:6px 10px;background:{back};color:{front}'><span>🐍 Ouroboros</span><span style='color:{good}'>🐍 Landing 54%</span>"
    f"<span>🐍 2 waiting to land</span><span style='color:{bad}'>🐍 1 failed</span><span style='color:{bad}'>🐍 Queue stopped</span></div>"
    for back, front, good, bad in (("#f4f4f4", "#555", "#2e7d32", "#c62828"), ("#1a1a1a", "#aaa", "#7cc47f", "#f48771")))
TAB = """<body style='margin:0;background:#fff;color:#444;display:flex;align-items:center;gap:24px;padding:12px'>
<svg width=96 viewBox='0 0 48 48' fill=currentColor><path d='PATH'/></svg>
<svg width=18 viewBox='0 0 48 48' fill=currentColor><path d='PATH'/></svg>"""
WIDTHS = (300, 230)     # a usual sidebar, and a very narrow one
BOTS = (("here", "With the bot Shopkeeper open"), ("there", "With the bot Packer open"))     # each has its own choice


def shoot(browser, page, picture, width, height, profile, sharp=1):
    picture.unlink(missing_ok=True)
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files", "--no-first-run",
                    f"--user-data-dir={profile}", "--virtual-time-budget=1500", f"--window-size={width},{height}", f"--force-device-scale-factor={sharp}",
                    "--default-background-color=00000000", f"--screenshot={picture}", page], check=True, capture_output=True, timeout=60)
    print(picture)


def main():
    browser = next(each for each in BROWSERS if Path(each).exists())
    pictures = HERE / "pictures"
    pictures.mkdir(exist_ok=True)
    head = f"<head><style>:root{{{LIGHT}}}:root.dark{{{DARK}}}</style><base href='../'><script src='preview/stub.js'></script>"
    PAGE.write_text((HERE.parent / "index.html").read_text("utf-8").replace("<head>", head), "utf-8")
    profile = tempfile.mkdtemp(prefix="ouroboros-preview-")
    try:
        for state in sys.argv[1:] or HEIGHTS:
            height, widths = HEIGHTS[state], (450,) if state == "readme" else WIDTHS
            frames = "".join(f"<iframe src='page.html?state={state}&theme={theme}' style='border:0;width:{width}px;height:{height}px'></iframe>"
                             for theme in ("light", "dark") for width in widths)
            if state == "bots":
                frames = "".join(f"<div style='color:#fff;font:13px system-ui'><p style='margin:6px'>{title}</p><iframe src='page.html?state={each}&theme={theme}' "
                                 f"style='border:0;width:300px;height:{height - 30}px'></iframe></div>" for theme in ("light", "dark") for each, title in BOTS)
            both = HERE / "both.html"
            both.write_text(f"<body style='margin:0;display:flex;gap:8px;background:#888'>{frames}", "utf-8")
            if state == "readme":       # sharp also on screens with a high resolution
                shoot(browser, both.as_uri(), ROOT / "docs/panel.png", 2 * 450 + 8, height, profile, 2)
            else:
                shoot(browser, both.as_uri(), pictures / f"{state}.png", 4 * 300 + 24 if state == "bots" else 2 * sum(WIDTHS) + 24, height, profile)
        if not sys.argv[1:]:
            both.write_text(ICON, "utf-8")
            shoot(browser, both.as_uri(), ROOT / "icon.png", 256, 256, profile)
            both.write_text(TAB.replace("PATH", json.loads((ROOT / "orca-plugin.json").read_text("utf-8"))["contributes"]["panels"][0]["icon"]["path"]), "utf-8")
            shoot(browser, both.as_uri(), pictures / "tab-icon.png", 240, 120, profile)
            both.write_text("<meta charset=utf-8>" + BAR, "utf-8")
            shoot(browser, both.as_uri(), pictures / "status-bar.png", 560, 60, profile)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        PAGE.unlink(missing_ok=True)
        (HERE / "both.html").unlink(missing_ok=True)


main()
