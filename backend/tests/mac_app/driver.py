"""Uses a Mac app the way a person does: finds controls through accessibility, then sends real mouse and key events."""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass, field

import Quartz
from ApplicationServices import (
    AXIsProcessTrusted, AXUIElementCopyAttributeValue, AXUIElementCreateApplication, AXUIElementPerformAction,
    AXUIElementSetAttributeValue, AXValueCreate, AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType,
)

KEYS = {"return": 36, "escape": 53, "down": 125, "a": 0, "g": 5, "q": 12}
CLICKABLE = {
    "AXButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem", "AXRadioButton", "AXLink", "AXDisclosureTriangle", "AXCheckBox",
}


before_click = None  # called with a description, the place and, for a drag, its end


class NotFound(Exception):
    pass


def trusted() -> bool:
    return bool(AXIsProcessTrusted())


def pids(pattern: str, exact: bool = False) -> list[int]:
    result = subprocess.run(["pgrep", "-x" if exact else "-f", pattern], capture_output=True, text=True)
    return [int(p) for p in result.stdout.split()]


def attribute(element, name):
    error, value = AXUIElementCopyAttributeValue(element, name, None)
    return value if error == 0 else None


@dataclass
class Node:
    element: object
    role: str
    names: list[str]
    frame: tuple[float, float, float, float]
    enabled: bool
    depth: int
    children: list["Node"] = field(default_factory=list)

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.frame
        return x + w / 2, y + h / 2

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def clean(text: str) -> str:
    return " ".join(text.split())


def read(element, depth: int = 0) -> Node:
    role = str(attribute(element, "AXRole") or "")
    names = []
    for name in ("AXTitle", "AXDescription", "AXValue", "AXHelp"):
        value = attribute(element, name)
        if isinstance(value, str) and value.strip():
            names.append(clean(value))
    x = y = w = h = 0.0
    position, size = attribute(element, "AXPosition"), attribute(element, "AXSize")
    if position is not None and size is not None:
        point, area = AXValueGetValue(position, kAXValueCGPointType, None)[1], AXValueGetValue(size, kAXValueCGSizeType, None)[1]
        x, y, w, h = point.x, point.y, area.width, area.height
    node = Node(element, role, names, (x, y, w, h), attribute(element, "AXEnabled") is not False, depth)
    if depth < 40 and role != "AXMenuBar":
        node.children = [read(child, depth + 1) for child in attribute(element, "AXChildren") or []]
    inner = clean(" ".join(n.names[0] for n in node.walk() if n.role == "AXStaticText" and n.names))
    if inner and inner not in names:
        node.names.append(inner)
    return node


class App:
    def __init__(self, process: str):
        self.process = process

    def pid(self) -> int:
        found = pids(self.process, exact=True)
        if not found:
            raise NotFound(f"{self.process} isn't running")
        return found[0]

    def root(self):
        return AXUIElementCreateApplication(self.pid())

    def windows(self) -> list:
        return list(attribute(self.root(), "AXWindows") or [])

    def nodes(self) -> list[Node]:
        return [node for window in self.windows() for node in read(window).walk()]

    def text(self) -> str:
        return "\n".join(n.names[0] for n in self.nodes() if n.role == "AXStaticText" and n.names)

    def find(self, name: str, near: str | None = None, roles=CLICKABLE, seconds: float = 10) -> Node:
        """The control with this name. With near, the one on the same line as that text."""
        deadline = time.time() + seconds
        while True:
            nodes = self.nodes()
            found = [n for n in nodes if n.role in roles and name in n.names]
            found = found or [n for n in nodes if n.role in roles and any(t.startswith(name) for t in n.names)]
            labels = [n for n in nodes if near and n.role == "AXStaticText" and near in n.names]
            if found and near and labels:
                found.sort(key=lambda n: abs(n.center[1] - labels[0].center[1]))
            if found and (labels or not near):
                return found[0]
            if time.time() > deadline:
                raise NotFound(f"'{name}'" + (f" beside '{near}'" if near else "") + " is not on the screen")
            time.sleep(0.5)

    def click(self, name: str, near: str | None = None, roles=CLICKABLE, seconds: float = 10, right: bool = False) -> None:
        self.activate()
        node = self.find(name, near, roles, seconds)
        if not node.enabled:
            raise NotFound(f"'{name}' is greyed out")
        AXUIElementPerformAction(node.element, "AXScrollToVisible")
        time.sleep(0.2)
        node = self.find(name, near, roles, seconds)  # it may have moved
        (right_click if right else click)(*node.center, name)
        time.sleep(0.5)

    def problems(self) -> set[str]:
        return {line for line in self.text().splitlines() if line.startswith(("Failed: ", "Could not "))}

    def wait_for(self, text: str, seconds: float = 15) -> None:
        deadline = time.time() + seconds
        before = self.problems()
        while not any(text in t for n in self.nodes() for t in n.names):
            new = self.problems() - before
            if new and not any(text in t for t in new):
                raise AssertionError(f"The app shows: {new.pop()}")  # waiting on would be pointless
            if time.time() > deadline:
                raise NotFound(f"The text '{text}' did not appear within {seconds:.0f} s")
            time.sleep(0.5)

    def wait_gone(self, text: str, seconds: float = 15) -> None:
        deadline = time.time() + seconds
        while any(text in t for n in self.nodes() for t in n.names):
            if time.time() > deadline:
                raise NotFound(f"The text '{text}' was still there after {seconds:.0f} s")
            time.sleep(0.5)

    def activate(self) -> None:
        root = self.root()
        if attribute(root, "AXFrontmost"):
            return
        AXUIElementSetAttributeValue(root, "AXFrontmost", True)
        for window in self.windows()[:1]:
            AXUIElementPerformAction(window, "AXRaise")
        time.sleep(0.7)

    def place(self, x: float, y: float, width: float, height: float) -> tuple[float, float]:
        """Moves and resizes the first window. Returns the size it really got."""
        window = self.windows()[0]
        AXUIElementSetAttributeValue(window, "AXPosition", AXValueCreate(kAXValueCGPointType, Quartz.CGPointMake(x, y)))
        AXUIElementSetAttributeValue(window, "AXSize", AXValueCreate(kAXValueCGSizeType, Quartz.CGSizeMake(width, height)))
        time.sleep(0.8)
        size = AXValueGetValue(attribute(window, "AXSize"), kAXValueCGSizeType, None)[1]
        return size.width, size.height

    def dump(self) -> str:
        return "\n".join(
            f"{'  ' * n.depth}{n.role} {n.names[:2]} {[round(v) for v in n.frame]}{'' if n.enabled else ' greyed'}"
            for n in self.nodes() if n.names or n.role in CLICKABLE
        )


def screen_size() -> tuple[float, float]:
    bounds = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return bounds.size.width, bounds.size.height


def use_bigger_screen() -> tuple[float, float]:
    """GitHub's virtual screen starts at 1024 x 768, smaller than the app's normal window."""
    display = Quartz.CGMainDisplayID()
    modes = Quartz.CGDisplayCopyAllDisplayModes(display, None) or []
    sizes = {(Quartz.CGDisplayModeGetWidth(m), Quartz.CGDisplayModeGetHeight(m)): m for m in modes}
    print("Screen sizes on offer:", sorted(sizes))
    fitting = [s for s in sizes if 1280 <= s[0] <= 1920 and 900 <= s[1] <= 1200]
    if fitting:
        Quartz.CGDisplaySetDisplayMode(display, sizes[max(fitting)], None)
        time.sleep(3)
    return screen_size()


def _mouse(kind, x: float, y: float, button=Quartz.kCGMouseButtonLeft) -> None:
    event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, 1)
    # No keys held. A mouse event takes the current modifier state, and after key("q", "command")
    # Command stayed set, so the next click was a Cmd+click (adds to the selection, opens no menu).
    Quartz.CGEventSetFlags(event, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def right_click(x: float, y: float, what: str) -> None:
    if before_click:
        before_click(f"Right click {what}", (x, y), None)
    _mouse(Quartz.kCGEventMouseMoved, x, y)
    time.sleep(0.15)
    _mouse(Quartz.kCGEventRightMouseDown, x, y, Quartz.kCGMouseButtonRight)
    time.sleep(0.08)
    _mouse(Quartz.kCGEventRightMouseUp, x, y, Quartz.kCGMouseButtonRight)


def click(x: float, y: float, what: str) -> None:
    if before_click:
        before_click(f"Click {what}", (x, y), None)
    _mouse(Quartz.kCGEventMouseMoved, x, y)
    time.sleep(0.15)
    _mouse(Quartz.kCGEventLeftMouseDown, x, y)
    time.sleep(0.08)
    _mouse(Quartz.kCGEventLeftMouseUp, x, y)


def drag_to(start: tuple[float, float], end: tuple[float, float], what: str) -> None:
    """Holds the button down at the end. Call drop() to let go."""
    if before_click:
        before_click(f"Drag {what}", start, end)
    _mouse(Quartz.kCGEventMouseMoved, *start)
    time.sleep(0.3)
    _mouse(Quartz.kCGEventLeftMouseDown, *start)
    time.sleep(0.6)
    for step in range(1, 41):
        _mouse(Quartz.kCGEventLeftMouseDragged, *(a + (b - a) * step / 40 for a, b in zip(start, end)))
        time.sleep(0.03)
    for wiggle in (3, -3, 0):
        _mouse(Quartz.kCGEventLeftMouseDragged, end[0] + wiggle, end[1])
        time.sleep(0.2)


def drop(at: tuple[float, float]) -> None:
    _mouse(Quartz.kCGEventLeftMouseUp, *at)
    time.sleep(1)


def key(name: str, *modifiers: str) -> None:
    flags = 0
    for modifier in modifiers:
        flags |= {"command": Quartz.kCGEventFlagMaskCommand, "shift": Quartz.kCGEventFlagMaskShift}[modifier]
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, KEYS[name], down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.05)
    time.sleep(0.3)


def write(text: str) -> None:
    for letter in text:
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventSetFlags(event, 0)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(letter.encode("utf-16-le")) // 2, letter)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.02)
    time.sleep(0.3)
