"""
Test whether NTE accepts WM_KEYDOWN/WM_KEYUP via PostMessage without focus.

Run this while NTE is open but you are NOT focused on it (click somewhere else first).
If the rod casts after the countdown -> PostMessage works -> background fishing is possible.
If nothing happens                  -> game uses Raw/DirectInput -> needs focus.

Usage:
    python test_postmessage.py          -- lists windows, sends F
    python test_postmessage.py --list   -- just list windows and exit
"""

import sys
import time
import ctypes
import ctypes.wintypes as wintypes

user32 = ctypes.windll.user32

WM_KEYDOWN = 0x0100
WM_KEYUP   = 0x0101
VK_F       = 0x46

_EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)


def list_windows():
    results = []

    def _cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        title = buf.value.strip()
        if title:
            results.append((hwnd, title))
        return True

    user32.EnumWindows(_EnumWindowsProc(_cb), 0)
    return results


def find_nte(windows):
    keywords = ["neverness", "nte", "everness"]
    return [
        (hwnd, title)
        for hwnd, title in windows
        if any(k in title.lower() for k in keywords)
    ]


def post_key(hwnd, vk):
    user32.PostMessageW(hwnd, WM_KEYDOWN, vk, 0)
    time.sleep(0.08)
    user32.PostMessageW(hwnd, WM_KEYUP,   vk, 0)


def main():
    windows = list_windows()

    if "--list" in sys.argv:
        print("All visible windows:")
        for hwnd, title in windows:
            print(f"  {hwnd:#010x}  {title}")
        return

    matches = find_nte(windows)

    if not matches:
        print("NTE window not found. Run with --list to see all windows.")
        print("Make sure the game is running.")
        return

    for hwnd, title in matches:
        print(f"Found NTE window: {hwnd:#010x}  '{title}'")

    hwnd = matches[0][0]

    print()
    print("Switch away from NTE now (click your desktop, browser, etc.).")
    print("Sending F key in 5 seconds — watch if the rod casts without you clicking NTE.")
    for i in range(5, 0, -1):
        print(f"  {i}...", end="\r", flush=True)
        time.sleep(1)

    print("Sending F via PostMessage...          ")
    post_key(hwnd, VK_F)
    time.sleep(0.5)

    print()
    print("Result:")
    print("  Rod cast?  -> PostMessage works -> background mode is possible")
    print("  Nothing?   -> game uses Raw/DirectInput -> focus required")


if __name__ == "__main__":
    main()
