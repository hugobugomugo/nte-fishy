"""
NTE (Neverness to Everness) - Auto Fisher
==========================================
Platform: Windows 10, 1920x1080, Steam (native)
Capture:  mss (fast Windows screen capture)
Input:    ctypes SendInput with DirectInput scan codes (run as Administrator)

Requirements:
    pip install -r requirements_windows.txt
    OR run build_exe.bat to compile NTE_AutoFisher.exe

Run:
    python nte_autofisher.py
    -- OR --
    NTE_AutoFisher.exe  (after building)

Controls (terminal window):
    Ctrl+C = stop cleanly

Calibration:
    python nte_autofisher.py --calibrate
    Saves debug PNGs to %TEMP%\nte_* so you can inspect what the bot sees.

Multi-monitor:
    Set MONITOR_INDEX below (1 = primary, 2 = secondary on the right, etc.)
    mss numbers monitors starting at 1; index 0 is the virtual combined screen.
"""

import sys
import os
import time
import ctypes
import signal
import tempfile
import cv2
import numpy as np
import mss
from ctypes import wintypes

# ─────────────────────────────────────────────
#  DISPLAY
#  Game running at 1920x1080 fullscreen.
#  Set MONITOR_INDEX to whichever monitor the game runs on.
#  All region coords are in that monitor's local pixel space (0,0 = top-left of monitor).
# ─────────────────────────────────────────────

MONITOR_INDEX = 1   # 1 = primary monitor

_sct = mss.mss()
_monitor = _sct.monitors[MONITOR_INDEX]   # {"left":0, "top":0, "width":1920, "height":1080, ...}
_MON_LEFT = _monitor["left"]
_MON_TOP  = _monitor["top"]

SCALE = 1.0   # capture is native 1:1 at 1080p — no scaling needed

def s(x):
    """Scale a logical coordinate (no-op at SCALE=1.0, keep for easy re-targeting)."""
    return int(x * SCALE)


# ─────────────────────────────────────────────
#  REGIONS  (1920x1080 logical pixels, relative to game monitor top-left)
#
#  BITE_BANNER_REGION:  dark pill banner at top-center that pops in on bite
#  BAR:                 fishing mini-game bar at top of screen during tracking
# ─────────────────────────────────────────────

HOOK_ICON_REGION   = {"top": 637, "left": 1237, "width": 112, "height":  97}   # kept for calibration
BITE_BANNER_REGION = {"top": 116, "left":  285, "width": 787, "height": 131}
# BAR: track spans ~x200-1710 at 1080p; icons (Fish Stamina / Fishing Line) sit below the track.
# height=55 captures only the track row — avoids the icons which share yellow/teal tones.
BAR                = {"top":  30, "left":  525, "width": 862,  "height":  80}

TMP = tempfile.gettempdir()   # usually C:\Users\<user>\AppData\Local\Temp


def _abs_region(region):
    """Convert monitor-local region dict to absolute screen coords for mss."""
    return {
        "left":   _MON_LEFT + s(region["left"]),
        "top":    _MON_TOP  + s(region["top"]),
        "width":  s(region["width"]),
        "height": s(region["height"]),
    }


def crop_region(img, region):
    """Crop a region dict from a full-monitor screenshot (already scaled)."""
    t = s(region["top"])
    l = s(region["left"])
    b = t + s(region["height"])
    r = l + s(region["width"])
    return img[t:b, l:r]


# ─────────────────────────────────────────────
#  HSV COLOR RANGES  (unchanged from Linux version)
# ─────────────────────────────────────────────

BANNER_DIFF_THRESHOLD = 1_000_000   # smaller region than 2560x1440, threshold scaled ×0.5625

BITE_BLUE_LOWER     = np.array([85,  150, 180])
BITE_BLUE_UPPER     = np.array([115, 255, 255])

TEAL_LOWER  = np.array([75,  190, 190])
TEAL_UPPER  = np.array([100, 255, 255])

WHITE_LOWER = np.array([18,  115, 240])
WHITE_UPPER = np.array([40,  150, 255])

MIN_TEAL_AREA  = 30
MIN_WHITE_AREA = 8

# ─────────────────────────────────────────────
#  TIMING
# ─────────────────────────────────────────────

STARTUP_DELAY    = 5.0
BITE_POLL_DELAY  = 0.08
BITE_TIMEOUT     = 40.0
CAST_WAIT        = 2.5
HOOK_DELAY       = 0.5
DEAD_ZONE_PX     = 20
LOOP_DELAY       = 0.04
BAR_GONE_CONFIRM = 25
CATCH_ANIM_WAIT  = 2.0
POST_ESC_WAIT    = 1.0

# ─────────────────────────────────────────────
#  SCREEN CAPTURE via mss
# ─────────────────────────────────────────────

def capture_screen():
    """Full monitor capture — used by calibration mode."""
    with mss.mss() as sct:
        shot = sct.grab(_sct.monitors[MONITOR_INDEX])
        return cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)


def capture_region(region):
    """Capture only the specified region (absolute screen coords). Fast path."""
    abs_r = _abs_region(region)
    shot = _sct.grab(abs_r)
    return cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)


# ─────────────────────────────────────────────
#  KEY INPUT via ctypes SendInput (DirectInput scan codes)
#  Must run as Administrator — Steam games run elevated and block
#  input from lower-integrity processes.
#  Scan codes:  ESC=0x01  A=0x1E  D=0x20  F=0x21
# ─────────────────────────────────────────────

INPUT_KEYBOARD     = 1
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP    = 0x0002

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk",         wintypes.WORD),
        ("wScan",       wintypes.WORD),
        ("dwFlags",     wintypes.DWORD),
        ("time",        wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 28)]

class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


def _send_key(scan_code, key_up=False):
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if key_up else 0)
    ki  = _KEYBDINPUT(wVk=0, wScan=scan_code, dwFlags=flags, time=0, dwExtraInfo=None)
    inp = _INPUT(type=INPUT_KEYBOARD, _u=_INPUT_UNION(ki=ki))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


SC_F   = 0x21
SC_ESC = 0x01
SC_A   = 0x1E
SC_D   = 0x20


def _press(sc):
    _send_key(sc, key_up=False)
    time.sleep(0.05)
    _send_key(sc, key_up=True)

def _down(sc):
    _send_key(sc, key_up=False)

def _up(sc):
    _send_key(sc, key_up=True)


# ─────────────────────────────────────────────
#  STATE
# ─────────────────────────────────────────────

running  = False
key_held = None   # 'a', 'd', or None


def hold(direction):
    global key_held
    if key_held == direction:
        return
    release_keys()
    if direction == 'a':
        _down(SC_A)
    else:
        _down(SC_D)
    key_held = direction


def release_keys():
    global key_held
    if key_held == 'a':
        _up(SC_A)
    elif key_held == 'd':
        _up(SC_D)
    key_held = None


def release_all_keys():
    release_keys()


# ─────────────────────────────────────────────
#  DETECTION
# ─────────────────────────────────────────────

def detect_bite(banner_crop, prev_frame):
    diff  = cv2.absdiff(banner_crop, prev_frame)
    score = int(np.sum(diff))
    return score >= BANNER_DIFF_THRESHOLD, score


_MORPH = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))


def find_cx(mask, last_x=None, morph=True):
    if morph:
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _MORPH)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = [c for c in contours if cv2.contourArea(c) > 0]
    if not contours:
        return None, 0

    def get_cx(c):
        M = cv2.moments(c)
        return int(M["m10"] / M["m00"]) if M["m00"] else 0

    if last_x is not None:
        best = min(contours, key=lambda c: abs(get_cx(c) - last_x))
    else:
        best = max(contours, key=cv2.contourArea)

    area = cv2.contourArea(best)
    M    = cv2.moments(best)
    if M["m00"] == 0:
        return None, 0
    return int(M["m10"] / M["m00"]), area


def detect_bar(bar_crop, last_white_x=None):
    hsv = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)

    teal_mask  = cv2.inRange(hsv, TEAL_LOWER,  TEAL_UPPER)
    white_mask = cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER)

    teal_cx,  teal_area  = find_cx(teal_mask)
    white_cx, white_area = find_cx(white_mask, last_x=last_white_x, morph=False)
    print(
        f"\r  [raw] teal_px={cv2.countNonZero(teal_mask)} teal_area={teal_area:.0f}"
        f" yellow_px={cv2.countNonZero(white_mask)} yellow_area={white_area:.0f}    ",
        end="", flush=True,
    )

    if teal_area  < MIN_TEAL_AREA:  teal_cx  = None
    if white_area < MIN_WHITE_AREA: white_cx = None

    if teal_cx  is not None: teal_cx  = int(teal_cx  / SCALE)
    if white_cx is not None: white_cx = int(white_cx / SCALE)

    return teal_cx, white_cx


# ─────────────────────────────────────────────
#  BOT PHASES
# ─────────────────────────────────────────────

def phase_cast_and_wait():
    print("[1/4] Casting...")
    _press(SC_F)
    time.sleep(CAST_WAIT)

    deadline = time.time() + BITE_TIMEOUT
    print("[2/4] Waiting for bite...")

    prev_frame  = capture_region(BITE_BANNER_REGION)
    bite_streak = 0
    last_score  = 0

    while running and time.time() < deadline:
        banner_crop = capture_region(BITE_BANNER_REGION)
        bite, score = detect_bite(banner_crop, prev_frame)
        prev_frame  = banner_crop
        print(f"  diff: {score}", end="\r")

        if bite:
            bite_streak += 1
            last_score   = score
        else:
            bite_streak = 0

        if bite_streak >= 2:
            print(f"[3/4] Bite! (diff: {last_score}) — hooking fish...")
            _press(SC_F)
            time.sleep(HOOK_DELAY)
            return True

        time.sleep(BITE_POLL_DELAY)

    if running:
        print("[!] No bite — recasting.")
    return False


def phase_track():
    print("[4/4] Tracking bar...")
    no_bar_frames = 0
    last_white_x  = None
    saved         = False

    while running:
        bar_crop = capture_region(BAR)

        if not saved:
            cv2.imwrite(os.path.join(TMP, "nte_bar_live.png"), bar_crop)
            hsv = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)
            t   = cv2.countNonZero(cv2.inRange(hsv, TEAL_LOWER,  TEAL_UPPER))
            y   = cv2.countNonZero(cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER))
            print(f"  [dbg] teal={t} yellow={y} saved {TMP}\\nte_bar_live.png")
            saved = True

        teal_cx, white_cx = detect_bar(bar_crop, last_white_x)
        if white_cx is not None:
            last_white_x = white_cx

        if teal_cx is None:
            no_bar_frames += 1
            print(
                f"\r  no bar ({no_bar_frames}/{BAR_GONE_CONFIRM}) teal=None yellow={white_cx}    ",
                end="", flush=True,
            )
            if no_bar_frames >= BAR_GONE_CONFIRM:
                release_keys()
                print("\n[OK] Bar gone — fish caught or line broke.")
                return
            time.sleep(LOOP_DELAY)
            continue
        else:
            no_bar_frames = 0

        if white_cx is None:
            release_keys()
            time.sleep(LOOP_DELAY)
            continue

        diff   = teal_cx - white_cx
        action = "HOLD" if abs(diff) <= DEAD_ZONE_PX else ("D>" if diff > 0 else "<A")
        print(
            f"\r  teal={teal_cx:4d} yellow={white_cx:4d} diff={diff:+4d} [{action}]    ",
            end="", flush=True,
        )

        if abs(diff) <= DEAD_ZONE_PX:
            release_keys()
        elif diff > 0:
            hold('d')
        else:
            hold('a')

        time.sleep(LOOP_DELAY)

    release_all_keys()


def phase_post_catch():
    print(f"    Waiting {CATCH_ANIM_WAIT}s for catch animation...")
    time.sleep(CATCH_ANIM_WAIT)
    if running:
        print("    Pressing ESC...")
        _press(SC_ESC)
        time.sleep(POST_ESC_WAIT)


# ─────────────────────────────────────────────
#  CALIBRATION MODE
# ─────────────────────────────────────────────

def calibration_mode():
    print("\n=== CALIBRATION MODE ===")
    print(f"Monitor {MONITOR_INDEX}: {_monitor['width']}x{_monitor['height']} at ({_MON_LEFT},{_MON_TOP})")
    print(f"Saving debug images to {TMP}\\")
    print("Press Ctrl+C to stop continuous capture.\n")

    i = 0
    try:
        while True:
            img = capture_screen()
            if i == 0:
                print(f"  mss capture size: {img.shape[1]}x{img.shape[0]}")

            banner_crop = crop_region(img, BITE_BANNER_REGION)
            bar_crop    = crop_region(img, BAR)

            prev = banner_crop if i == 0 else prev_banner  # noqa: F821
            bite, score = detect_bite(banner_crop, prev)
            prev_banner = banner_crop  # noqa: F841

            teal_cx, white_cx = detect_bar(bar_crop)

            # Annotate banner
            banner_disp = cv2.resize(banner_crop,
                (BITE_BANNER_REGION["width"], BITE_BANNER_REGION["height"] * 2))
            status = "BITE!" if bite else "waiting"
            color  = (0, 255, 255) if bite else (100, 100, 100)
            cv2.putText(banner_disp, f"{status} (diff={score})", (5, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
            cv2.imwrite(os.path.join(TMP, "nte_banner.png"), banner_disp)

            # Annotate bar
            bar_disp = cv2.resize(bar_crop, (BAR["width"], BAR["height"] * 8))
            if teal_cx is not None:
                cv2.line(bar_disp, (teal_cx, 0), (teal_cx, bar_disp.shape[0]), (0, 255, 0), 2)
            if white_cx is not None:
                cv2.line(bar_disp, (white_cx, 0), (white_cx, bar_disp.shape[0]), (0, 0, 255), 2)
            cv2.putText(bar_disp, f"Teal={teal_cx} Yellow={white_cx}", (10, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 255), 2)
            cv2.imwrite(os.path.join(TMP, "nte_bar.png"), bar_disp)

            print(
                f"\r  [{i:04d}] diff={score} bite={bite} | teal={teal_cx} yellow={white_cx}   ",
                end="", flush=True,
            )
            i += 1
            time.sleep(0.5)

    except KeyboardInterrupt:
        print(f"\n\nDone. Check {TMP}\\nte_banner.png and {TMP}\\nte_bar.png")


# ─────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────

def bot_loop():
    global running
    running = True
    try:
        while running:
            bit = phase_cast_and_wait()
            if not running:
                break
            if bit:
                phase_track()
                if running:
                    phase_post_catch()
    finally:
        release_all_keys()
        running = False


def _check_admin():
    try:
        is_admin = ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        is_admin = False
    if not is_admin:
        print("=========================================")
        print("  WARNING: not running as Administrator!")
        print("  Steam games block input from lower-")
        print("  integrity processes. Right-click the")
        print("  script / exe and choose")
        print("  'Run as administrator'.")
        print("=========================================\n")


def main():
    global running

    _check_admin()

    if "--calibrate" in sys.argv:
        calibration_mode()
        return

    print("=========================================")
    print("  NTE Auto Fisher  —  Windows 10  1080p")
    print("=========================================")
    print(f"  Monitor {MONITOR_INDEX}: {_monitor['width']}x{_monitor['height']}")
    print(f"  Starting in {int(STARTUP_DELAY)}s — switch to game now!")
    print("  Ctrl+C to stop")
    print("=========================================\n")

    def handle_stop(sig, frame):
        global running
        print("\n[!] Stopping...")
        running = False
        release_all_keys()
        sys.exit(0)

    signal.signal(signal.SIGINT,  handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    time.sleep(STARTUP_DELAY)
    bot_loop()


if __name__ == "__main__":
    main()
