"""无限易窗口的鼠标键盘小工具（无限易是自绘界面, 无障碍接口读不到控件, 只能按坐标操作）

坐标一律是「窗口截图里的像素坐标」, 即 shot 命令存下来的图里的位置。

用法:
  python tools/gui.py wins                     列出无限易进程的可见窗口
  python tools/gui.py shot out.png [标题片段]   截图
  python tools/gui.py click X Y [标题片段]      左键单击
  python tools/gui.py dclick X Y [标题片段]     左键双击
  python tools/gui.py rclick X Y [标题片段]     右键单击
  python tools/gui.py wheel X Y N [标题片段]    滚轮, N 为格数, 负数向下
  python tools/gui.py type 文本                 输入文本（发给当前焦点）
  python tools/gui.py key enter|tab|esc|...     按键, 可写 ctrl+a
"""

import ctypes
import sys
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ctypes.windll.shcore.SetProcessDpiAwareness(2)

PROCESS_NAMES = ("infinitrader.exe",)

VK = {
    "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "f5": 0x74,
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(type=1, u=_U(ki=KEYBDINPUT(vk, scan, flags, 0, None)))


def _proc_name(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    buf = ctypes.create_unicode_buffer(520)
    size = wintypes.DWORD(520)
    kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return buf.value.rsplit("\\", 1)[-1].lower()


def windows() -> list[tuple[int, str, tuple[int, int, int, int]]]:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _proc_name(pid.value) not in PROCESS_NAMES:
            return True
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if rect.right - rect.left > 50 and rect.bottom - rect.top > 50:
            found.append((hwnd, title.value, (rect.left, rect.top, rect.right, rect.bottom)))
        return True

    user32.EnumWindows(callback, 0)
    return found


def pick(title_part: str = "") -> tuple[int, str, tuple[int, int, int, int]]:
    wins = [w for w in windows() if title_part in w[1]]
    if not wins:
        raise SystemExit(f"找不到窗口: {title_part!r}")
    fg = user32.GetForegroundWindow()
    for w in wins:
        if w[0] == fg:
            return w
    return wins[0]


def focus(hwnd: int) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    if user32.GetForegroundWindow() != hwnd:
        _send(_key(VK["alt"]), _key(VK["alt"], flags=2))
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)


def click(x: int, y: int, title_part: str = "", count: int = 1, right: bool = False) -> None:
    hwnd, _, (left, top, _, _) = pick(title_part)
    focus(hwnd)
    user32.SetCursorPos(left + x, top + y)
    time.sleep(0.15)
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
    for _ in range(count):
        _send(INPUT(type=0, u=_U(mi=MOUSEINPUT(0, 0, 0, down, 0, None))),
              INPUT(type=0, u=_U(mi=MOUSEINPUT(0, 0, 0, up, 0, None))))
        time.sleep(0.08)


def wheel(x: int, y: int, notches: int, title_part: str = "") -> None:
    hwnd, _, (left, top, _, _) = pick(title_part)
    focus(hwnd)
    user32.SetCursorPos(left + x, top + y)
    time.sleep(0.1)
    step = 120 if notches > 0 else -120
    for _ in range(abs(notches)):
        _send(INPUT(type=0, u=_U(mi=MOUSEINPUT(0, 0, ctypes.c_ulong(step & 0xFFFFFFFF).value, 0x0800, 0, None))))
        time.sleep(0.05)


def type_text(text: str) -> None:
    for ch in text:
        _send(_key(scan=ord(ch), flags=4), _key(scan=ord(ch), flags=4 | 2))
        time.sleep(0.02)


def press(combo: str) -> None:
    keys = [VK[k] if k in VK else ord(k.upper()) for k in combo.lower().split("+")]
    for vk in keys:
        _send(_key(vk))
    for vk in reversed(keys):
        _send(_key(vk, flags=2))


def shot(path: str, title_part: str = "") -> None:
    from PIL import ImageGrab
    hwnd, title, rect = pick(title_part)
    focus(hwnd)
    time.sleep(0.2)
    ImageGrab.grab(bbox=rect, all_screens=True).save(path)
    print(f"{title} {rect} -> {path}")


def main() -> None:
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "wins":
        fg = user32.GetForegroundWindow()
        for hwnd, title, rect in windows():
            print(hwnd, "*" if hwnd == fg else " ", repr(title), rect, f"{rect[2] - rect[0]}x{rect[3] - rect[1]}")
    elif cmd == "shot":
        shot(args[0], *args[1:2])
    elif cmd in ("click", "dclick", "rclick"):
        click(int(args[0]), int(args[1]), *args[2:3], count=2 if cmd == "dclick" else 1, right=cmd == "rclick")
    elif cmd == "wheel":
        wheel(int(args[0]), int(args[1]), int(args[2]), *args[3:4])
    elif cmd == "type":
        type_text(args[0])
    elif cmd == "key":
        press(args[0])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
