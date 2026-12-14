"""Uses every feature of the installed Mac app, with a picture of each step.

Usage: walkthrough.py <app> <output folder>. Meant for GitHub's Macs: it replaces ~/manga and the app's data.
Writes report.html with all pictures. A failed step doesn't stop the others, except those that need it.
steps.txt beside this file can limit it to some steps. The library is then filled directly, without the app.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import zipfile
from pathlib import Path

from PIL import Image

import driver
import samples
from samples import LONG_PAGES
from driver import App, NotFound, drag_to, drop, key, pids, write

BUNDLE, OUT = Path(sys.argv[1]), Path(sys.argv[2])
HOME = Path.home()
DATA = HOME / "Library/Application Support/mokuromanager"
MANGA = HOME / "manga"
FILES = HOME / "mm-samples"
FAKE = HOME / "mm-fake-colab"
MANAGER, WORKER = "mokuro_backend.manager", "mokuro_backend.ocr_worker"
BROWSERS = ("Safari", "Google Chrome", "firefox", "Microsoft Edge")
FIELD = {"AXTextField", "AXTextArea"}

app = App("mokuromanager")
results: list[dict] = []
timeline: list[dict] = []  # for making a video from the pictures
steps: list[tuple] = []
sample: dict = {}


def step(section: str, title: str, expect: str):
    def add(action):
        steps.append((section, title, expect, action))
        return action
    return add


def picture(caption: str = "", wait: float = 0.6, **place) -> Path:
    result = results[-1]
    name = f"{len(results):02}-{len(result['pictures']) + 1}.png"
    time.sleep(wait)
    taken = time.time()
    subprocess.run(["screencapture", "-x", str(OUT / name)], check=True)
    result["pictures"].append((name, caption))
    timeline.append({"file": name, "time": taken, "step": len(results), "title": result["title"], "caption": caption, **place})
    return OUT / name


def picture_of_click(what: str, start, end) -> None:
    """The picture stays as it is. make_slideshow.py draws the red circle."""
    picture(what, wait=0, click=start, drag_end=end, screen=driver.screen_size())


# Steps that can't work without an earlier one.
LOCAL, COLAB, CONNECTED = "Set up local processing", "Set up Colab", "Sign in with a wrong code, then a right one"
NEEDS = {
    "Run one volume and queue another": LOCAL, "Cancel the running volume": "Run one volume and queue another",
    "Read from the Activity list": "Cancel the running volume", "Dismiss a finished job and fold the Activity list": "Cancel the running volume",
    "Quit during OCR, then continue": LOCAL, "Google's real sign-in page": COLAB, CONNECTED: COLAB,
    "Process a volume on Colab": CONNECTED, "Shut down the machine": "Process a volume on Colab", "No free machine": CONNECTED,
    "Disconnect": CONNECTED, "An update for a part": COLAB, "Process the dropped folder": "Drag a folder from Finder",
}


def chosen_steps() -> list[tuple]:
    lines = Path(__file__).with_name("steps.txt").read_text(encoding="utf-8").splitlines()
    wanted = {line.strip() for line in lines if line.strip() and not line.startswith("#")}
    if not wanted:
        return steps
    unknown = wanted - {title for _, title, _, _ in steps}
    if unknown:
        sys.exit(f"steps.txt names unknown steps: {unknown}")
    while more := {NEEDS[title] for title in wanted if title in NEEDS} - wanted:
        wanted |= more
    if any(section == "Import" for section, title, _, _ in steps if title in wanted):
        # Imports build the library the later steps use, so they run together, on an empty library.
        wanted |= {title for section, title, _, _ in steps if section == "Import"}
    return [s for s in steps if s[1] in wanted]


def fill_library() -> None:
    """What the import steps would have left."""
    MANGA.mkdir()
    shutil.copytree(sample["series"], MANGA / "Sample Series")
    shutil.copytree(sample["long"], MANGA / "Long Volume")
    shutil.copytree(FILES / "work/zipped", MANGA / "Zipped Volume")
    shutil.copytree(FILES / "work/rar", MANGA / "Rar Volume")
    shutil.copytree(sample["loose"], MANGA / "unnamed_volume_00000000")
    shutil.copytree(FILES / "work/Finished Book", MANGA / "Finished/Finished Book")
    with zipfile.ZipFile(sample["finished"]) as zf:
        zf.extract("Finished Book.mokuro", MANGA / "Finished")


def check(condition, problem: str) -> None:
    if not condition:
        raise AssertionError(problem)


def until(condition, seconds: float, problem: str) -> None:
    deadline = time.time() + seconds
    while not condition():
        check(time.time() < deadline, f"{problem} (waited {seconds:.0f} s)")
        time.sleep(0.5)


def running() -> bool:
    return bool(pids("mokuromanager", exact=True))


def launch() -> None:
    subprocess.run(["open", str(BUNDLE)], check=True)
    until(lambda: running() and pids(MANAGER) and app.windows(), 40, "The app did not start")
    # The Setup window hides the buttons behind it, also from accessibility.
    until(lambda: any(t in ("Pick files", "Skip for now") for n in app.nodes() for t in n.names), 30, "The app's window stayed empty")
    time.sleep(2)
    app.place(20, 40, *WINDOW)


def quit_app() -> None:
    if running():
        app.activate()
        key("q", "command")
    until(lambda: not running() and not pids(MANAGER) and not pids(WORKER), 20, "The app or its backend kept running")


def allow_prompts() -> None:
    """macOS asks before an app may read Downloads and similar folders."""
    for process in ("UserNotificationCenter", "universalAccessAuthWarn"):
        try:
            prompt = App(process)
            if prompt.windows():
                picture("macOS asks for permission. The script allows it")
                for name in ("Allow", "OK"):
                    try:
                        prompt.click(name, seconds=1)
                        return
                    except NotFound:
                        pass
        except NotFound:
            pass


def showing(name: str) -> bool:
    return any(name in n.names and n.role in driver.CLICKABLE for n in app.nodes())


def close_setup() -> None:
    """Setup's last button says Done after anything was changed in it, Skip for now on a first visit
    with nothing set up, else Close (SetupDialog.svelte)."""
    for name in ("Done", "Close", "Skip for now"):
        if showing(name):
            app.click(name)
            return
    app.click("Done")  # reports what the window shows


def panel_open() -> bool:
    return len(app.windows()) > 1 or any(n.role == "AXSheet" for n in app.nodes())


def choose(path: Path, select_all: bool = False, caption: str = "The Mac file window") -> None:
    """Uses the open file window: Cmd+Shift+G, the path, Return."""
    until(panel_open, 10, "The file window did not open")
    time.sleep(1)
    key("g", "command", "shift")
    time.sleep(1)
    write(str(sorted(path.iterdir())[0] if select_all else path))
    time.sleep(1)
    key("return")
    time.sleep(1.5)
    if select_all:
        key("a", "command")
    picture(caption)
    key("return")
    until(lambda: not panel_open(), 10, "The file window did not close")
    time.sleep(0.7)
    allow_prompts()


def pick(path: Path, folder: bool = False, **options) -> None:
    app.click("Pick folders" if folder else "Pick files")
    choose(path, **options)


def process_files() -> None:
    app.click("Process files")
    until(lambda: "Ready to import" not in app.text(), 30, "The import did not finish")
    time.sleep(1)


def menu(volume: str, item: str | None = None) -> None:
    app.click(volume)
    app.find("Exclude", seconds=5)
    if item:
        app.click(item)


def close_browsers() -> None:
    for name in BROWSERS:
        subprocess.run(["pkill", "-x", name])
    time.sleep(1)


def browser(seconds: float) -> App:
    until(lambda: any(pids(b, exact=True) for b in BROWSERS), 20, "No browser opened")
    time.sleep(seconds)
    return App(next(b for b in BROWSERS if pids(b, exact=True)))


def setup_done(part: str, seconds: float) -> None:
    def done() -> bool:
        try:
            return app.find("Remove", near=part, seconds=0.1) is not None and (DATA / "envs").is_dir()
        except NotFound:
            return False
    until(lambda: done() and not any("so far" in t or "Downloading" in t for t in app.text().splitlines()), seconds, f"{part} did not finish")


# ---------------------------------------------------------------- First launch

@step("First launch", "Open the app", "The Setup window over an empty library. It offers Local processing and Google Colab, and no NVIDIA.")
def _():
    launch()
    app.wait_for("Choose how to run OCR")
    image = Image.open(picture()).convert("RGB")
    image.thumbnail((1000, 1000))
    data = image.tobytes()
    red = sum(abs(r - 200) < 45 and abs(g - 64) < 45 and abs(b - 44) < 45 for r, g, b in zip(data[::3], data[1::3], data[2::3]))
    check(red > 20, "The picture doesn't show the app. macOS may be blocking screenshots")
    check("NVIDIA support" not in app.text(), "NVIDIA is offered on a Mac")
    check(MANGA.is_dir(), "~/manga was not created")


@step("First launch", "Skip for now", "The empty library with 'Add your first manga'.")
def _():
    app.click("Skip for now")
    app.wait_for("Add your first manga")


@step("First launch", "Change the theme and back", "The Display menu, the window dark, then light, then following the system again.")
def _():
    app.click("Display")
    app.click("Dark")
    picture("Dark")
    app.click("Light")
    picture("Light")
    app.click("System")
    key("escape")
    app.wait_gone("Show page count")


# ---------------------------------------------------------------- Import

@step("Import", "Pick a file", "The Mac file window, then the import list with Zipped Volume.zip.")
def _():
    pick(sample["zip"])
    app.wait_for("Ready to import")
    app.find("Remove Zipped Volume.zip")


@step("Import", "Pick a folder", "Long Volume is added to the import list.")
def _():
    pick(sample["long"], folder=True)
    app.find("Remove Long Volume")


@step("Import", "Remove one entry, then clear the list", "First only Long Volume is left, then the list is gone.")
def _():
    app.click("Remove Zipped Volume.zip")
    app.wait_gone("Zipped Volume.zip")
    picture("One entry removed")
    app.click("Clear")
    app.wait_gone("Ready to import")


@step("Import", "Drag a folder from Finder", "While dragging: the app shows 'Drop to add to the import list'. After: Sample Series is in the list.")
def _():
    width, height = driver.screen_size()
    app.place(0, 40, 640, 560)
    subprocess.run(["open", str(sample["series"].parent)], check=True)
    finder = App("Finder")
    until(lambda: finder.windows(), 10, "Finder did not open")
    time.sleep(1.5)
    finder.place(650, 40, max(360, min(700, width - 660)), 420)
    finder.activate()
    item = finder.find("Sample Series", roles={"AXImage", "AXTextField", "AXStaticText", "AXCell", "AXRow", "AXGroup"})
    target = (320, 300)
    try:
        drag_to(item.center, target, "Sample Series into the app")
        picture("Still holding the folder over the app")
    finally:
        drop(target)
    allow_prompts()
    app.find("Remove Sample Series", seconds=5)


@step("Import", "Process the dropped folder", "Sample Series appears with 巻 1 and 巻 2 and their covers.")
def _():
    for window in App("Finder").windows():
        close = driver.attribute(window, "AXCloseButton")
        if close:
            driver.AXUIElementPerformAction(close, "AXPress")
    app.place(20, 40, *WINDOW)
    process_files()
    allow_prompts()
    app.find("巻 1")
    app.find("巻 2")
    check(len(list((MANGA / "Sample Series/巻 1").glob("*.png"))) == 2, "The pages are not in ~/manga/Sample Series/巻 1")


@step("Import", "Import a ZIP, a RAR and a folder together", "Zipped Volume, Rar Volume and Long Volume appear under Single volumes.")
def _():
    pick(sample["zip"])
    pick(sample["rar"])
    pick(sample["long"], folder=True)
    picture("The list before processing")
    process_files()
    for name, pages in (("Zipped Volume", 3), ("Rar Volume", 2), ("Long Volume", LONG_PAGES)):
        check(len(list((MANGA / name).glob("*.png"))) == pages, f"{name} doesn't have its {pages} pages")
        app.find(name)


@step("Import progress", "Import a large folder", "While it copies, the import list shows 'Copying … of …' with a bar. After: Big Volume is in the library.")
def _():
    big = FILES / "Big Volume"
    if not big.exists():
        # 4 GB, so the copy lasts long enough to be seen: one sample page, made big with bytes after its end.
        page = sorted(sample["long"].glob("*.png"))[0].read_bytes() + os.urandom(4_000_000)
        big.mkdir()
        for number in range(1, 1001):
            (big / f"{number:04}.png").write_bytes(page)
    pick(big, folder=True)
    # Written just now, the pages are still in memory and copied in a moment: read them from the disk.
    subprocess.run(["sudo", "-n", "purge"], check=False)
    app.click("Process files")
    until(lambda: "Copying" in app.text(), 30, "No progress was shown while copying")
    picture("Copying, with the bar")
    check(" of " in app.text(), "The progress doesn't say how much of the total is copied")
    until(lambda: "Ready to import" not in app.text(), 300, "The import did not finish")
    check(len(list((MANGA / "Big Volume").glob("*.png"))) == 1000, "Big Volume doesn't have its 1000 pages")
    app.find("Big Volume")


@step("Import", "Import loose pictures", "The list says 3 loose files will become one volume. After: unnamed_volume_… with 3 pages.")
def _():
    pick(sample["loose"], select_all=True)
    app.wait_for("3 loose files will become one volume")
    picture("The list before processing")
    process_files()
    check(len(list(MANGA.glob("unnamed_volume_*/*.png"))) == 3, "The loose pictures did not become one volume")


@step("Import", "Import a damaged ZIP", "A message says that Broken.zip could not be extracted.")
def _():
    pick(sample["broken"])
    app.click("Process files")
    app.wait_for("Could not extract Broken.zip")
    picture("The error message")
    shown = sum(n.role == "AXStaticText" and "Could not extract Broken.zip" in " ".join(n.names) for n in app.nodes())
    check(shown == 1, f"The message is shown {shown} times")
    while any("Dismiss" == t for n in app.nodes() for t in n.names):
        app.click("Dismiss")


@step("Import", "Import something that is already there", "The app asks before replacing Zipped Volume. The script keeps it once (nothing new is imported), then replaces it.")
def _():
    if "Ready to import" in app.text():
        app.click("Clear")
    pick(sample["zip"])
    marker = MANGA / "Zipped Volume/marker.txt"
    marker.write_text("old")
    app.click("Process files")
    app.wait_for("Some of this is already in your library")
    picture("The question")
    app.click("Keep existing")
    app.wait_gone("Some of this is already in your library")
    check(marker.exists(), "'Keep existing' replaced the volume")
    pick(sample["zip"])  # Keep existing finishes the import, which empties the list
    app.click("Process files")
    app.click("Replace")
    until(lambda: not marker.exists(), 15, "'Replace' did not replace the volume")
    app.wait_gone("Ready to import")


@step("Import", "Import a ZIP that already has OCR", "Finished Book appears as Ready, although no OCR is set up.")
def _():
    pick(sample["finished"])
    process_files()
    app.find("Finished Book")
    app.wait_for("Ready")
    check((MANGA / "Finished/Finished Book.mokuro").exists(), "The .mokuro file was not imported")


# ---------------------------------------------------------------- Volumes

@step("Volumes", "Open a volume's menu", "First a volume without OCR: Read, Open in Mokuro Reader and Export ZIP are grey. Then Finished Book: Generate mokuro is grey.")
def _():
    menu("Long Volume")
    picture("A volume without OCR")
    check(not app.find("Read").enabled and not app.find("Export ZIP").enabled, "Read or Export isn't greyed out")
    key("escape")
    menu("Finished Book")
    picture("A volume with OCR")
    check(app.find("Read").enabled and not app.find("Generate mokuro").enabled, "The wrong entries are greyed out")
    key("escape")


@step("Volumes", "Info", "Manga, volume, number of pages and location of Finished Book.")
def _():
    menu("Finished Book", "Info")
    app.wait_for(str(MANGA / "Finished/Finished Book"))
    picture()
    app.click("Close")


def page_shown(used: App, title: str) -> bool:
    return any(title in str(driver.attribute(w, "AXTitle")) for w in used.windows())


@step("Volumes", "Read", "The browser shows the pages of Finished Book.")
def _():
    close_browsers()
    menu("Finished Book", "Read")
    used = browser(2)
    try:
        # The first start of Safari can take long.
        until(lambda: page_shown(used, "Finished Book"), 45, "The browser doesn't show Finished Book")
        time.sleep(2)
        picture(f"Opened in {used.process}")
    finally:
        close_browsers()
    check((MANGA / "Finished/Finished Book.html").exists(), "The page to read was not made")


@step("Volumes", "Open in Mokuro Reader", "Safari is the default browser here and doesn't allow this. The app says so, says what to do instead and opens no browser.")
def _():
    menu("Finished Book", "Open in Mokuro Reader")
    app.wait_for("Safari doesn't allow this import")
    time.sleep(3)
    picture("The message")
    check(not any(pids(b, exact=True) for b in BROWSERS), "A browser was opened")
    app.click("Dismiss")


@step("Volumes", "Export ZIP", "The Mac save window, then the export in the Activity panel: saved as Finished Book.zip.")
def _():
    target = HOME / "mm-export"
    target.mkdir(exist_ok=True)
    menu("Finished Book", "Export ZIP")
    choose(target, caption="The Mac save window")
    until(lambda: (target / "Finished Book.zip").exists(), 15, "No ZIP was saved")
    app.wait_for("Saved as Finished Book.zip")
    app.click("Dismiss export of Finished Book")
    names = zipfile.ZipFile(target / "Finished Book.zip").namelist()
    check("Finished Book.mokuro" in names and "Finished Book/001.png" in names, f"The ZIP holds {names}")


@step("Volumes", "Export several volumes and import them again", "The menu of the series Sample Series offers Export ZIP (2). Importing that ZIP asks before replacing, then both volumes are where they were.")
def _():
    target = HOME / "mm-export"
    target.mkdir(exist_ok=True)
    app.click("Sample Series", right=True)  # the series heading: the menu for all its volumes
    app.find("Exclude", seconds=5)
    picture("The menu of a series")
    app.click("Export ZIP (2)")
    choose(target, caption="The Mac save window")
    bundle = target / "mokuro manager - 2 volumes.zip"
    until(lambda: bundle.exists(), 30, "No ZIP was saved")
    app.wait_for(f"Saved as {bundle.name}")
    app.click("Dismiss export of 2 volumes")
    names = zipfile.ZipFile(bundle).namelist()
    check("mokuromanager-export.json" in names, f"The ZIP has no list of its volumes: {names[:5]}")
    check({n.split("/")[1] for n in names if n.startswith("Sample Series/") and n.count("/") == 2} == {"巻 1", "巻 2"}, f"The ZIP holds {names[:8]}")
    marker = MANGA / "Sample Series/巻 1/marker.txt"
    marker.write_text("old")
    pick(bundle)
    app.click("Process files")
    app.wait_for("Some of this is already in your library")
    picture("The question")
    app.click("Replace")
    until(lambda: not marker.exists(), 30, "'Replace' did not replace the volume")
    app.wait_gone("Ready to import")
    volumes = sorted(p.name for p in (MANGA / "Sample Series").iterdir() if p.is_dir())
    check(volumes == ["巻 1", "巻 2"], f"Sample Series now holds {volumes}")
    check(not (MANGA / bundle.stem).exists(), "The ZIP was imported as a new title")


@step("Volumes", "Exclude", "The app asks first. The script keeps the volume once, then removes it from the library.")
def _():
    name = next(MANGA.glob("unnamed_volume_*")).name
    menu(name, "Exclude")
    app.wait_for("Exclude this volume?")
    picture("The question")
    app.click("Keep")
    check((MANGA / name).exists(), "'Keep' removed the volume")
    menu(name, "Exclude")
    app.wait_for("Exclude this volume?")
    app.click("Exclude")
    until(lambda: not (MANGA / name).exists(), 10, "The volume was not removed")
    check(len(list(sample["loose"].glob("*.png"))) == 3, "The original files were touched")


# ---------------------------------------------------------------- Local OCR

@step("Local OCR", "Generate before anything is set up", "The Setup window opens.")
def _():
    menu("Long Volume", "Generate mokuro")
    app.wait_for("Choose how to run OCR")


@step("Local OCR", "Start the setup and cancel it", "A moving progress bar, then the Enable button again.")
def _():
    app.click("Enable", near="Local processing")
    time.sleep(6)
    picture("Installing")
    app.click("Cancel", near="Local processing")
    app.find("Enable", near="Local processing", seconds=20)
    check(not (DATA / "envs/local").exists(), "A cancelled setup left something behind")


@step("Local OCR", "Set up local processing", "Progress while it downloads, then 'Enabled'.")
def _():
    if showing("Pick files"):  # the shelf is in view: Setup is closed (the earlier steps leave it open, unless they did not run)
        app.click("Setup")
    app.click("Enable", near="Local processing")
    time.sleep(12)
    picture("Installing the packages")
    def packages_ready() -> bool:
        text = app.text()
        check("Could not install" not in text, "The app says that it could not install the packages")
        return "Downloading the OCR models" in text or (DATA / "envs/local/.installed").exists()
    until(packages_ready, 420, "The packages did not install")
    picture("Later")
    setup_done("Local processing", 420)
    picture("Finished")
    close_setup()


@step("Local OCR", "Run one volume and queue another", "Long Volume is being read and 巻 1 waits. Activity shows 'Local OCR runs on the CPU'.")
def _():
    menu("Long Volume", "Generate mokuro")
    app.wait_for("Loading OCR models", 20)
    picture("Loading the models")
    menu("巻 1", "Generate mokuro")
    # Any page: the fork reads several pages at once, so the count can skip numbers.
    until(lambda: re.search(rf"Page [1-9]\d* of {LONG_PAGES}\b", app.text()), 120, "No page was read")
    picture("Reading pages")
    app.wait_for("Waiting", 5)
    app.wait_for("Local OCR runs on the CPU", 5)


@step("Local OCR", "Cancel the running volume", "Long Volume is cancelled and leaves the Activity list. 巻 1 starts and finishes.")
def _():
    app.click("Cancel Long Volume")
    app.wait_gone("Cancel Long Volume")
    picture("Cancelled")
    app.wait_for("Finished 2 pages", 120)
    check((MANGA / "Sample Series/巻 1.mokuro").exists(), "巻 1 has no .mokuro file")


@step("Local OCR", "Read from the Activity list", "The browser shows 巻 1, which was just processed.")
def _():
    app.click("Read")
    used = browser(8)
    picture(f"Opened in {used.process}")
    close_browsers()


@step("Local OCR", "Dismiss a finished job and fold the Activity list", "The list is folded and opened again, then 巻 1 leaves it.")
def _():
    # Folding first: 巻 1 is the only job left (the cancelled one left the list), so dismissing it hides the list.
    app.click("Activity")
    picture("Folded")
    app.click("Activity")
    app.click("Dismiss 巻 1")
    picture("Dismissed")
    app.wait_gone("Dismiss 巻 1")


@step("Local OCR", "Quit during OCR, then continue", "After reopening, Long Volume continues where it stopped and becomes Ready.")
def _():
    # Finished pages are kept outside the library while a volume isn't done (pages.py).
    saved = lambda: list((DATA / "pages").glob("*/best/Long Volume/*.json"))  # noqa: E731
    before = len(saved())
    menu("Long Volume", "Generate mokuro")
    until(lambda: len(saved()) >= before + 2, 120, "OCR did not continue")
    quit_app()
    kept = len(saved())
    check(kept >= before + 2, "Finished pages were lost")
    check(not any(MANGA.rglob("_ocr*")), "Pages were saved in the library")
    launch()
    picture("After reopening")
    menu("Long Volume", "Generate mokuro")
    app.wait_for(f"Finished {LONG_PAGES} pages", 480)
    check((MANGA / "Long Volume.mokuro").exists() and (MANGA / "Long Volume.html").exists(), "The results are missing")
    check(not saved(), "The pages of the finished volume were kept")


# ---------------------------------------------------------------- Colab

@step("Colab", "Choose Colab before it is set up", "The Setup window opens.")
def _():
    app.click("Colab")
    app.find("Enable", near="Google Colab")


@step("Colab", "Set up Colab", "Google Colab becomes 'Enabled'.")
def _():
    if showing("Pick files"):  # Setup is closed when earlier steps were left out
        app.click("Setup")
    app.click("Enable", near="Google Colab")
    setup_done("Google Colab", 180)
    picture()
    close_setup()


@step("Colab", "Google's real sign-in page", "The app explains Colab. Then Google's page opens in the browser and the app asks for the code. The script stops there.")
def _():
    app.click("Colab")
    app.wait_for("Process on Google Colab")
    picture("The explanation")
    app.click("Connect Google account")
    used = browser(8)
    picture(f"Google's page in {used.process}")
    close_browsers()
    app.activate()
    app.wait_for("then paste the code it shows you", 10)
    picture("The app asks for the code")
    app.click("Cancel")


@step("Colab, with a fake Google", "Sign in with a wrong code, then a right one", "First 'Google didn't accept that code'. Then the header says Connected. From here on, Google is faked.")
def _():
    install_fake()
    for code, text in (("wrong", "Google didn't accept that code"), ("good", "Connected")):
        if "Process on Google Colab" not in " ".join(t for n in app.nodes() for t in n.names):
            app.click("Colab")
        app.click("Connect Google account")
        time.sleep(3)
        close_browsers()
        app.activate()
        field = next(n for n in app.nodes() if n.role in FIELD)
        driver.click(*field.center, "the code field")
        write(code)
        app.click("Connect")
        app.wait_for(text)
        picture(f"After the {code} code")


@step("Colab, with a fake Google", "Process a volume on Colab", "Starting a machine, uploading, reading pages, finished. The log can be opened.")
def _():
    menu("Zipped Volume")
    picture("The menu says 'on Colab'")
    app.click("Generate mokuro on Colab")
    app.wait_for("Starting a GPU machine", 15)
    picture("Starting")
    app.wait_for("Installing mokuro", 30)
    picture("Installing")
    app.wait_for("Page 1 of 3", 60)
    app.click("Show Colab log")
    picture("Reading pages, with the log")
    app.wait_for("Finished 3 pages", 60)
    check((MANGA / "Zipped Volume.mokuro").exists(), "The result is missing")


@step("Colab, with a fake Google", "Shut down the machine", "First the app says the machine is on. After Shut down, that message is gone.")
def _():
    app.wait_for("The Colab machine is on")
    picture("The machine is on")
    app.click("Shut down")
    app.wait_gone("The Colab machine is on")
    check("stop" in (FAKE / "calls").read_text(), "The machine was not stopped")


@step("Colab, with a fake Google", "No free machine", "The job is paused with a reason and offers Retry on Colab and Finish locally. Finish locally then completes it.")
def _():
    (FAKE / "mode").write_text("no-gpu")
    menu("Rar Volume", "Generate mokuro on Colab")
    app.find("Finish locally", seconds=40)
    picture("Paused")
    app.click("Finish locally")
    app.wait_for("Finished 2 pages", 120)


@step("Colab, with a fake Google", "Disconnect", "The connected account, then 'Local' is selected again.")
def _():
    app.click("Connected")
    app.wait_for("fake.account@example.com")
    picture("The account")
    app.click("Disconnect")
    app.wait_gone("fake.account@example.com")
    check(not (FAKE / "signed-in").exists(), "The sign-in was not removed")


# ---------------------------------------------------------------- Setup and library

@step("Setup", "An update for a part", "After an app update with new packages, Setup offers Update for Google Colab. The script runs it.")
def _():
    quit_app()
    (DATA / "envs/colab/.installed").write_text("colab older")
    launch()
    app.click("Setup")
    app.find("Update", near="Google Colab")
    picture("Update is offered")
    app.click("Update", near="Google Colab")
    until(lambda: (DATA / "envs/colab/.installed").read_text() != "colab older" if (DATA / "envs/colab/.installed").exists() else False, 120, "The update did not finish")
    app.wait_gone("Update", 20)


@step("Setup", "Change the library folder and back", "Setup shows the new folder and the library is empty. Then ~/manga again with all volumes.")
def _():
    other = HOME / "mm-other-library"
    other.mkdir(exist_ok=True)
    if not showing("Change"):  # Setup is left open by "An update for a part", unless that didn't run
        app.click("Setup")
    app.click("Change")
    choose(other)
    app.wait_for(str(other))
    picture("Another folder")
    app.click("Change")
    choose(MANGA)
    app.wait_for(str(MANGA))
    close_setup()
    app.find("Long Volume")


@step("Setup", "The library folder is missing", "The app says the folder wasn't found. Once it is back, reopening the app shows the volumes again.")
def _():
    quit_app()
    hidden = HOME / "manga-away"
    MANGA.rename(hidden)
    try:
        launch()
        app.wait_for("Your library folder wasn't found")
        picture("The folder is missing")
        check(not MANGA.exists(), "The app made an empty library instead of reporting it")
        quit_app()
    finally:
        hidden.rename(MANGA)
    launch()
    app.find("Long Volume", seconds=10)
    check("wasn't found" not in app.text(), "The message is still there")


@step("Setup", "Remove Colab and local processing", "Both parts offer Enable again.")
def _():
    app.click("Setup")
    for part, env in (("Google Colab", "colab"), ("Local processing", "local")):
        app.click("Remove", near=part)
        app.find("Enable", near=part, seconds=60)
        check(not (DATA / "envs" / env).exists(), f"{part} left its packages behind")
    picture()
    close_setup()


# ---------------------------------------------------------------- Window

@step("Window", "Different sizes", "Nothing overlaps or is cut off. The buttons stay at the right edge and the title on the left.")
def _():
    for width, height in ((1120, 700), (900, 700), (760, 640), (640, 480)):
        real = app.place(20, 40, width, height)
        picture(f"Asked for {width} x {height}, got {real[0]:.0f} x {real[1]:.0f}")
    real = app.place(20, 40, 300, 300)
    check(real[0] >= 640 and real[1] >= 480, f"The window got smaller than its minimum: {real}")
    app.place(20, 40, *WINDOW)


@step("Window", "Open the app a second time", "Still one window. A second copy doesn't start.")
def _():
    subprocess.run(["open", "-n", str(BUNDLE)], check=True)
    time.sleep(5)
    check(len(pids("mokuromanager", exact=True)) == 1, "Two copies are running")
    check(len(pids(MANAGER)) == 1, "Two backends are running")


@step("Window", "The backend crashes", "The app says what happened and offers Try again. That brings the library back.")
def _():
    for pid in pids(MANAGER):
        os.kill(pid, 9)
    app.wait_for("mokuro manager couldn't start")
    picture("After the crash")
    app.click("Try again")
    app.find("Long Volume", seconds=20)


@step("Window", "Close with the red button", "The desktop. The app and everything it started have ended.")
def _():
    close = driver.attribute(app.windows()[0], "AXCloseButton")
    x, y, w, h = driver.read(close).frame
    app.activate()
    driver.click(x + w / 2, y + h / 2, "the red button")
    until(lambda: not running() and not pids(MANAGER), 20, "The app kept running after its window was closed")


# ----------------------------------------------------------------

def install_fake() -> None:
    shutil.rmtree(FAKE, ignore_errors=True)
    FAKE.mkdir()
    shutil.copy2(samples.EXPECTED, FAKE / "expected.json")
    cli = DATA / "envs/colab/bin/colab"
    check(cli.exists(), "Colab is not set up, so its stand-in can't be installed")
    source = Path(__file__).with_name("fake_colab.py").read_text(encoding="utf-8")
    cli.unlink()
    cli.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
    cli.chmod(0o755)
    cli.with_name("fake-root").write_text(str(FAKE))


def recover() -> None:
    """Back to the plain library after a failed step."""
    close_browsers()
    try:
        for _ in range(3):
            if panel_open():
                key("escape")
        for name in ("Close menu", "Cancel", "Cancel import", "Keep", "Done", "Close", "Skip for now", "Continue in background", "Clear"):
            if running() and showing(name):
                app.click(name, seconds=1)
        app.find("Pick files", seconds=2)
    except Exception:
        for process in ("mokuromanager", MANAGER, WORKER):
            subprocess.run(["pkill", "-9", "-f", process if process != "mokuromanager" else "Contents/MacOS/mokuromanager"])
        time.sleep(2)
        try:
            launch()
        except Exception:
            traceback.print_exc()


def write_report() -> None:
    (OUT / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [r for r in results if r["problem"]]
    parts, section = [], None
    for number, r in enumerate(results, 1):
        if r["section"] != section:
            section = r["section"]
            parts.append(f"<h2>{html.escape(section)}</h2>")
        parts.append(f'<section class="{"bad" if r["problem"] else "good"}" id="s{number}"><h3>{number}. {html.escape(r["title"])} '
                     f'<span>{"Failed" if r["problem"] else "Passed"}</span></h3><p>You should see: {html.escape(r["expect"])}</p>')
        if r["problem"]:
            parts.append(f'<pre>{html.escape(r["problem"])}</pre>')
        for name, caption in r["pictures"]:
            parts.append(f'<figure><a href="{name}"><img loading="lazy" src="{name}" alt=""></a><figcaption>{html.escape(caption)}</figcaption></figure>')
        parts.append("</section>")
    failures = "".join(f'<li><a href="#s{results.index(r) + 1}">{html.escape(r["title"])}</a></li>' for r in failed)
    (OUT / "report.html").write_text(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Mac walkthrough</title>
<style>body{{font:16px/1.5 system-ui;max-width:1100px;margin:auto;padding:16px;background:#fff;color:#222}}img{{max-width:100%;border:1px solid #bbb}}
figure{{margin:12px 0 24px}}figcaption{{color:#555}}section{{border-left:5px solid #3a8a4d;padding-left:16px;margin:32px 0}}.bad{{border-color:#c8402c}}
h3 span{{font-size:14px;color:#3a8a4d}}.bad h3 span{{color:#c8402c}}pre{{white-space:pre-wrap;background:#f4f4f4;padding:8px}}</style>
<h1>mokuro manager on a Mac</h1><p>{len(results) - len(failed)} of {len(results)} steps passed. RAR sample: {sample.get("rar_kind", "?")}.
The Colab steps after the real sign-in page use a stand-in for Google.</p><ul>{failures}</ul>{"".join(parts)}""", encoding="utf-8")


def annotate(kind: str, text: str) -> None:
    print(f"::{kind}::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"), flush=True)


def main() -> None:
    global WINDOW
    OUT.mkdir(parents=True, exist_ok=True)
    if not driver.trusted():
        annotate("error", "macOS doesn't let this script control other apps (Accessibility permission)")
        sys.exit(1)
    width, height = driver.use_bigger_screen()
    WINDOW = (min(1120, width - 40), min(760, height - 120))
    if running():
        quit_app()
    for folder in (MANGA, DATA):
        shutil.rmtree(folder, ignore_errors=True)
    for domain in ("WebKit", "Caches"):
        shutil.rmtree(HOME / "Library" / domain / "com.tsuyushirazu.mokuromanager", ignore_errors=True)
    sample.update(samples.make_all(FILES, HOME / "Downloads"))
    dumps = []
    todo = chosen_steps()
    if len(todo) < len(steps):
        if not any(section == "Import" for section, *_ in todo):
            fill_library()
        if todo[0][1] != "Open the app":
            launch()
            app.click("Skip for now")
    for section, title, expect, action in todo:
        results.append({"section": section, "title": title, "expect": expect, "pictures": [], "problem": "", "seconds": 0})
        print(f"{len(results):2}. {title}", flush=True)
        if any(r["title"] == NEEDS.get(title) and r["problem"] for r in results):
            results[-1]["problem"] = f"Skipped, because it needs '{NEEDS[title]}'"
            continue
        started = time.time()
        driver.before_click = picture_of_click
        try:
            action()
            picture("At the end of the step")
        except Exception as e:
            driver.before_click = None
            where = traceback.extract_tb(e.__traceback__)
            line = next((f.lineno for f in reversed(where) if f.filename == __file__ and f.name == "_"), 0)
            results[-1]["problem"] = f"{type(e).__name__}: {e} (line {line})"
            print("    FAILED", results[-1]["problem"], flush=True)
            try:
                picture("When it failed")
                dumps.append(f"### {len(results)}. {title}\n{results[-1]['problem']}\n{app.dump()}")
            except Exception as problem:
                print("   ", problem)
            recover()
        results[-1]["seconds"] = round(time.time() - started)
        write_report()
    write_report()
    (OUT / "screen-contents-at-failures.txt").write_text("\n\n".join(dumps), encoding="utf-8")
    for log in ("manager.log", "ocr-worker.log", "setup.log", "colab.log"):
        if (DATA / log).exists():
            shutil.copy2(DATA / log, OUT)
    failed = [r for r in results if r["problem"]]
    annotate("notice", f"Screen {width:.0f} x {height:.0f}. {len(results) - len(failed)} of {len(results)} steps passed, "
                       f"{sum(len(r['pictures']) for r in results)} pictures.\n"
                       + "\n".join(f"{'FAIL' if r['problem'] else 'ok'} {i}. {r['title']} ({r['seconds']} s)" for i, r in enumerate(results, 1)))
    if failed:
        annotate("error", "\n".join(f"{results.index(r) + 1}. {r['title']}: {r['problem']}" for r in failed))
        annotate("warning", "First failure, what was on the screen:\n" + (dumps[0][:6000] if dumps else "unknown"))
    sys.exit(bool(failed))


WINDOW = (1120, 760)
if __name__ == "__main__":
    try:
        main()
    except Exception:  # outside the steps, which handle their own
        annotate("error", f"The walkthrough itself crashed.\n{traceback.format_exc()}")
        subprocess.run(["screencapture", "-x", str(OUT / "crashed.png")])
        sys.exit(1)
