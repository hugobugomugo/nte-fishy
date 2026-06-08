"""
NTE (Neverness to Everness) - Auto Fisher
==========================================
Cross-platform: Windows 10 (1920x1080)  |  Arch Linux / Wayland (2560x1440)
Capture:  mss (Windows)  |  grim (Linux)
Input:    ctypes SendInput (Windows)  |  ydotool (Linux)
UI:       Dear PyGui

Requirements:
    pip install -r requirements.txt
    Windows: also run as Administrator (game blocks input from lower-integrity processes)

Run:
    python nte_autofisher.py              -- with GUI
    python nte_autofisher.py --no-ui      -- headless, terminal only
    python nte_autofisher.py --calibrate  -- debug screenshots, no GUI

Multi-monitor (Windows):
    Set MONITOR_INDEX below. mss numbers from 1; 1 = primary.
"""

import sys
import os
import time
import ctypes
import signal
import tempfile
import threading
from collections import deque

import cv2
import numpy as np
import dearpygui.dearpygui as dpg

IS_WINDOWS = sys.platform == "win32"
TMP = tempfile.gettempdir()

# ─────────────────────────────────────────────
#  PLATFORM IMPORTS & MONITOR SETUP
# ─────────────────────────────────────────────

if IS_WINDOWS:
    import mss as _mss
    from ctypes import wintypes
    MONITOR_INDEX = 1
    _sct     = _mss.mss()
    _monitor = _sct.monitors[MONITOR_INDEX]
    _MON_LEFT = _monitor["left"]
    _MON_TOP  = _monitor["top"]
else:
    import subprocess
    import json
    GRIM_OUTPUT = "DP-1"

    def _get_monitor_offset(name):
        result = subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True)
        for m in json.loads(result.stdout):
            if m["name"] == name:
                return m["x"], m["y"]
        return 0, 0

    _MON_X, _MON_Y = _get_monitor_offset(GRIM_OUTPUT)

SCALE = 1.0

def s(x):
    return int(x * SCALE)


# ─────────────────────────────────────────────
#  REGIONS
#  Windows: 1920x1080 (Linux coords x 0.75)
#  Linux:   2560x1440
# ─────────────────────────────────────────────

if IS_WINDOWS:
    HOOK_ICON_REGION   = {"top": 637, "left": 1237, "width": 112, "height":  97}
    BITE_BANNER_REGION = {"top": 116, "left":  285, "width": 787, "height": 131}
    BAR                = {"top":  30, "left":  525, "width": 862, "height":  80}
    BANNER_DIFF_THRESHOLD = 1_000_000
else:
    HOOK_ICON_REGION   = {"top": 850, "left": 1650, "width": 150, "height": 130}
    BITE_BANNER_REGION = {"top": 155, "left":  380, "width": 1050, "height": 175}
    BAR                = {"top":  40, "left":  700, "width": 1150, "height": 107}
    BANNER_DIFF_THRESHOLD = 2_000_000


def crop_region(img, region):
    t = s(region["top"]);  l = s(region["left"])
    b = t + s(region["height"]); r = l + s(region["width"])
    return img[t:b, l:r]


# ─────────────────────────────────────────────
#  HSV COLOR RANGES
# ─────────────────────────────────────────────

TEAL_LOWER  = np.array([75,  190, 190])
TEAL_UPPER  = np.array([100, 255, 255])
WHITE_LOWER = np.array([18,  115, 240])
WHITE_UPPER = np.array([40,  150, 255])

BITE_BLUE_LOWER  = np.array([85,  150, 180])
BITE_BLUE_UPPER  = np.array([115, 255, 255])

MIN_TEAL_AREA  = 30
MIN_WHITE_AREA = 8


# ─────────────────────────────────────────────
#  TIMING  (mutable — Settings panel can override)
# ─────────────────────────────────────────────

STARTUP_DELAY    = 5.0
BITE_POLL_DELAY  = 0.08
BITE_TIMEOUT     = 40.0
CAST_WAIT        = 2.5
HOOK_DELAY       = 0.5
DEAD_ZONE_PX     = 20
LOOP_DELAY       = 0.04
BAR_GONE_CONFIRM = 25
CATCH_ANIM_WAIT  = 2.0   # minimum wait before checking for animation end
CATCH_MAX_WAIT   = 15.0  # hard cap — rare fish animations can be long
POST_ESC_WAIT    = 1.0


# ─────────────────────────────────────────────
#  SCREEN CAPTURE
# ─────────────────────────────────────────────

if IS_WINDOWS:
    def capture_screen():
        with _mss.mss() as sct:
            shot = sct.grab(sct.monitors[MONITOR_INDEX])
            return cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)

    def capture_region(region):
        abs_r = {
            "left":   _MON_LEFT + s(region["left"]),
            "top":    _MON_TOP  + s(region["top"]),
            "width":  s(region["width"]),
            "height": s(region["height"]),
        }
        shot = _sct.grab(abs_r)
        return cv2.cvtColor(np.array(shot), cv2.COLOR_BGRA2BGR)

else:
    def capture_screen():
        result = subprocess.run(
            ["grim", "-o", GRIM_OUTPUT, "-t", "png", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        arr = np.frombuffer(result.stdout, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)

    def capture_region(region):
        l, t = s(region["left"]), s(region["top"])
        w, h = s(region["width"]), s(region["height"])
        result = subprocess.run(
            ["grim", "-g", f"{_MON_X + l},{_MON_Y + t} {w}x{h}", "-t", "png", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        arr = np.frombuffer(result.stdout, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)


# ─────────────────────────────────────────────
#  KEY INPUT
# ─────────────────────────────────────────────

if IS_WINDOWS:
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

    _SC = {"f": 0x21, "escape": 0x01, "a": 0x1E, "d": 0x20}

    def _send_key(sc, key_up=False):
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if key_up else 0)
        ki  = _KEYBDINPUT(wVk=0, wScan=sc, dwFlags=flags, time=0, dwExtraInfo=None)
        inp = _INPUT(type=INPUT_KEYBOARD, _u=_INPUT_UNION(ki=ki))
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def key_press(key):
        sc = _SC[key]
        _send_key(sc, False); time.sleep(0.05); _send_key(sc, True)

    def key_down(key): _send_key(_SC[key], False)
    def key_up(key):   _send_key(_SC[key], True)

else:
    _YDO = {"f": "33", "escape": "1", "a": "30", "d": "32"}

    def key_press(key):
        c = _YDO[key]
        subprocess.run(["ydotool", "key", "--key-delay", "50", f"{c}:1", f"{c}:0"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def key_down(key):
        c = _YDO[key]
        subprocess.run(["ydotool", "key", "--key-delay", "0", f"{c}:1"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def key_up(key):
        c = _YDO[key]
        subprocess.run(["ydotool", "key", "--key-delay", "0", f"{c}:0"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ─────────────────────────────────────────────
#  BOT STATE  (GIL-safe for simple dict assignments)
# ─────────────────────────────────────────────

_state = {
    "running":       False,
    "status":        "Idle",
    "fish_count":    0,
    "teal_cx":       None,
    "white_cx":      None,
    "diff_score":    0,
    "session_start": None,
    "key_held":      None,
    # debug fields — written by bot thread every frame
    "dbg_mode":        False,
    "dbg_frame":       0,
    "dbg_teal_px":     0,
    "dbg_teal_area":   0.0,
    "dbg_yellow_px":   0,
    "dbg_yellow_area": 0.0,
    "dbg_drops":       0,     # how many times teal went None mid-track
    "dbg_prev_teal":   None,  # teal_cx last frame (for transition detection)
    "dbg_prev_yellow": None,
}
_log: deque = deque(maxlen=200)


def _log_msg(msg: str):
    print(msg)
    _log.append(msg)


# ─────────────────────────────────────────────
#  KEY HOLD STATE
# ─────────────────────────────────────────────

def _hold(direction):
    if _state["key_held"] == direction:
        return
    _release_keys()
    key_down(direction)
    _state["key_held"] = direction


def _release_keys():
    if _state["key_held"] in ("a", "d"):
        key_up(_state["key_held"])
    _state["key_held"] = None


def release_all_keys():
    _release_keys()


# ─────────────────────────────────────────────
#  DETECTION
# ─────────────────────────────────────────────

def detect_bite(banner_crop, prev_frame):
    score = int(np.sum(cv2.absdiff(banner_crop, prev_frame)))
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

    best = (min(contours, key=lambda c: abs(get_cx(c) - last_x))
            if last_x is not None else max(contours, key=cv2.contourArea))
    area = cv2.contourArea(best)
    M = cv2.moments(best)
    if M["m00"] == 0:
        return None, 0
    return int(M["m10"] / M["m00"]), area


def detect_bar(bar_crop, last_white_x=None):
    hsv        = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)
    teal_mask  = cv2.inRange(hsv, TEAL_LOWER,  TEAL_UPPER)
    white_mask = cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER)

    teal_px  = cv2.countNonZero(teal_mask)
    white_px = cv2.countNonZero(white_mask)

    teal_cx,  teal_area  = find_cx(teal_mask)
    white_cx, white_area = find_cx(white_mask, last_x=last_white_x, morph=False)

    teal_ok  = teal_area  >= MIN_TEAL_AREA
    white_ok = white_area >= MIN_WHITE_AREA
    if not teal_ok:  teal_cx  = None
    if not white_ok: white_cx = None

    # ── debug bookkeeping ─────────────────────────────────────────────────────
    frame = _state["dbg_frame"] + 1
    _state["dbg_frame"]       = frame
    _state["dbg_teal_px"]     = teal_px
    _state["dbg_teal_area"]   = teal_area
    _state["dbg_yellow_px"]   = white_px
    _state["dbg_yellow_area"] = white_area

    prev_t = _state["dbg_prev_teal"]
    prev_w = _state["dbg_prev_yellow"]

    teal_dropped    = prev_t  is not None and teal_cx  is None
    teal_recovered  = prev_t  is None     and teal_cx  is not None
    yellow_dropped  = prev_w  is not None and white_cx is None
    yellow_recovered= prev_w  is None     and white_cx is not None
    transition      = teal_dropped or teal_recovered or yellow_dropped or yellow_recovered

    if teal_dropped or yellow_dropped:
        _state["dbg_drops"] += 1

    if _state["dbg_mode"]:
        try:
            # verbose per-frame log — deque only, no print() to avoid stdout blocking at 25fps
            t_tag = "OK" if teal_ok  else f"FAIL(area={teal_area:.0f}<{MIN_TEAL_AREA})"
            w_tag = "OK" if white_ok else f"FAIL(area={white_area:.0f}<{MIN_WHITE_AREA})"
            _log.append(
                f"[f{frame:05d}] "
                f"teal px={teal_px:4d} area={teal_area:5.0f} cx={str(teal_cx):>5} {t_tag} | "
                f"yellow px={white_px:4d} area={white_area:5.0f} cx={str(white_cx):>5} {w_tag}"
            )
            if transition:
                evt = ("teal_drop"   if teal_dropped   else
                       "teal_recov"  if teal_recovered  else
                       "yellow_drop" if yellow_dropped  else "yellow_recov")
                disp   = cv2.resize(bar_crop,    (BAR["width"], BAR["height"] * 6))
                tm_big = cv2.resize(teal_mask,   (BAR["width"], BAR["height"] * 6))
                wm_big = cv2.resize(white_mask,  (BAR["width"], BAR["height"] * 6))
                disp[tm_big > 0] = (0, 220, 150)
                disp[wm_big > 0] = (0, 200, 255)
                if teal_cx is not None:
                    cv2.line(disp, (teal_cx, 0),  (teal_cx,  disp.shape[0]), (0, 255, 0),   2)
                if white_cx is not None:
                    cv2.line(disp, (white_cx, 0), (white_cx, disp.shape[0]), (255, 220, 0), 2)
                cv2.putText(disp, f"f{frame} {evt} t_px={teal_px} y_px={white_px}", (4, 20),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                path = os.path.join(TMP, f"nte_dbg_{frame:05d}_{evt}.png")
                cv2.imwrite(path, disp)
                _log_msg(f"[dbg] {evt.upper()} @ frame {frame} — saved {os.path.basename(path)}")
        except Exception as _de:
            _log.append(f"[dbg] err f{frame}: {_de}")

    _state["dbg_prev_teal"]   = teal_cx
    _state["dbg_prev_yellow"] = white_cx

    if teal_cx  is not None: teal_cx  = int(teal_cx  / SCALE)
    if white_cx is not None: white_cx = int(white_cx / SCALE)
    return teal_cx, white_cx


# ─────────────────────────────────────────────
#  BOT PHASES
# ─────────────────────────────────────────────

def phase_cast_and_wait():
    _state["status"] = "Casting..."
    _log_msg("[1/4] Casting...")
    key_press("f")
    time.sleep(CAST_WAIT)

    _state["status"] = "Waiting for bite"
    _log_msg("[2/4] Waiting for bite...")
    deadline    = time.time() + BITE_TIMEOUT
    prev_frame  = capture_region(BITE_BANNER_REGION)
    bite_streak = 0
    last_score  = 0

    while _state["running"] and time.time() < deadline:
        banner_crop = capture_region(BITE_BANNER_REGION)
        bite, score = detect_bite(banner_crop, prev_frame)
        prev_frame  = banner_crop
        _state["diff_score"] = score

        bite_streak = (bite_streak + 1) if bite else 0
        if bite:
            last_score = score

        if bite_streak >= 2:
            _state["status"] = "Fish on! Hooking..."
            _log_msg(f"[3/4] Bite! (diff={last_score}) — hooking...")
            key_press("f")
            time.sleep(HOOK_DELAY)
            return True

        time.sleep(BITE_POLL_DELAY)

    if _state["running"]:
        _log_msg("[!] No bite — recasting.")
    return False


def phase_track():
    _state["status"] = "Tracking bar"
    _log_msg("[4/4] Tracking bar...")
    no_bar_frames = 0
    last_white_x  = None

    while _state["running"]:
        bar_crop = capture_region(BAR)
        teal_cx, white_cx = detect_bar(bar_crop, last_white_x)
        if white_cx is not None:
            last_white_x = white_cx

        _state["teal_cx"]  = teal_cx
        _state["white_cx"] = white_cx

        if teal_cx is None:
            no_bar_frames += 1
            if no_bar_frames >= BAR_GONE_CONFIRM:
                _release_keys()
                _log_msg("[OK] Bar gone — caught or broke.")
                _state["status"]   = "Caught!"
                _state["teal_cx"]  = None
                _state["white_cx"] = None
                return
            time.sleep(LOOP_DELAY)
            continue

        no_bar_frames = 0

        if white_cx is None:
            _release_keys()
            time.sleep(LOOP_DELAY)
            continue

        diff   = teal_cx - white_cx
        action = "HOLD" if abs(diff) <= DEAD_ZONE_PX else ("D>" if diff > 0 else "<A")
        _state["status"] = f"Tracking  [{action}]"

        if abs(diff) <= DEAD_ZONE_PX:
            _release_keys()
        elif diff > 0:
            _hold("d")
        else:
            _hold("a")

        time.sleep(LOOP_DELAY)

    release_all_keys()


def _wait_catch_animation():
    """
    Wait until the catch animation finishes by watching for screen stability.
    Polls BITE_BANNER_REGION — the top-center UI area clears when the animation ends
    and the game returns to idle. Handles both short (normal) and long (rare fish) animations.
    """
    # Minimum wait so the animation has time to actually start before we poll.
    _state["status"] = "Catch animation..."
    time.sleep(CATCH_ANIM_WAIT)

    STABLE_NEEDED   = 3      # consecutive calm frames (0.45s) — was 8, too strict for post-catch UI
    POLL_INTERVAL   = 0.15   # s between frames
    CALM_THRESHOLD  = 300_000  # raised from 150k — post-catch popup has subtle animations

    prev   = capture_region(BITE_BANNER_REGION)
    stable = 0
    deadline = time.time() + (CATCH_MAX_WAIT - CATCH_ANIM_WAIT)
    timed_out = True

    while time.time() < deadline and _state["running"]:
        time.sleep(POLL_INTERVAL)
        curr  = capture_region(BITE_BANNER_REGION)
        score = int(np.sum(cv2.absdiff(curr, prev)))
        prev  = curr

        if score < CALM_THRESHOLD:
            stable += 1
            if stable >= STABLE_NEEDED:
                _log_msg(f"    Animation done (screen stable).")
                timed_out = False
                return
        else:
            stable = 0
        _state["status"] = f"Catch anim... stable {stable}/{STABLE_NEEDED}"

    if timed_out and _state["running"]:
        _log_msg(f"    Animation timeout ({CATCH_MAX_WAIT}s) — proceeding.")


def phase_post_catch():
    _wait_catch_animation()
    if _state["running"]:
        key_press("escape")
        _state["fish_count"] += 1
        _log_msg(f"    ESC — total fish: {_state['fish_count']}")
        time.sleep(POST_ESC_WAIT)


# ─────────────────────────────────────────────
#  BOT THREAD
# ─────────────────────────────────────────────

_bot_thread = None


def _bot_main():
    deadline = time.time() + STARTUP_DELAY
    while time.time() < deadline and _state["running"]:
        remaining = deadline - time.time()
        _state["status"] = f"Starting in {remaining:.0f}s..."
        time.sleep(0.05)

    if not _state["running"]:
        _state["status"] = "Idle"
        return

    try:
        while _state["running"]:
            bit = phase_cast_and_wait()
            if not _state["running"]:
                break
            if bit:
                try:
                    phase_track()
                except Exception as _te:
                    import traceback as _tb
                    _log_msg(f"[!] Track error (still catching): {_te}")
                    _log.append(_tb.format_exc().splitlines()[-1])
                    _release_keys()
                if _state["running"]:
                    phase_post_catch()
    except Exception as _e:
        import traceback as _tb
        _log_msg(f"[!] Bot crash: {_e}")
        for _l in _tb.format_exc().splitlines()[-5:]:
            _log.append(_l)
    finally:
        release_all_keys()
        _state["running"] = False
        _state["status"]  = "Stopped"


def _start_bot():
    global _bot_thread
    if _state["running"]:
        return
    _log.clear()
    _state["running"]       = True
    _state["status"]        = f"Starting in {int(STARTUP_DELAY)}s..."
    _state["session_start"] = time.time()
    _state["fish_count"]    = 0
    _state["teal_cx"]       = None
    _state["white_cx"]      = None
    _log_msg(f"Starting in {int(STARTUP_DELAY)}s — switch to game!")
    _bot_thread = threading.Thread(target=_bot_main, daemon=True)
    _bot_thread.start()


def _stop_bot():
    _state["running"] = False
    _state["status"]  = "Stopping..."
    _log_msg("[!] Stop requested.")


# ─────────────────────────────────────────────
#  CALIBRATION MODE  (no GUI)
# ─────────────────────────────────────────────

def calibration_mode():
    print(f"\n=== CALIBRATION MODE ===  output -> {TMP}")
    print("Ctrl+C to stop.\n")
    prev_banner = None
    i = 0
    try:
        while True:
            img = capture_screen()
            if i == 0:
                print(f"  capture size: {img.shape[1]}x{img.shape[0]}")

            banner_crop = crop_region(img, BITE_BANNER_REGION)
            bar_crop    = crop_region(img, BAR)

            if prev_banner is None:
                prev_banner = banner_crop
            bite, score = detect_bite(banner_crop, prev_banner)
            prev_banner = banner_crop
            teal_cx, white_cx = detect_bar(bar_crop)

            bd = cv2.resize(banner_crop,
                            (BITE_BANNER_REGION["width"], BITE_BANNER_REGION["height"] * 2))
            cv2.putText(bd, f"{'BITE' if bite else 'wait'} diff={score}", (5, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                        (0, 255, 255) if bite else (100, 100, 100), 2)
            cv2.imwrite(os.path.join(TMP, "nte_banner.png"), bd)

            bd2 = cv2.resize(bar_crop, (BAR["width"], BAR["height"] * 8))
            if teal_cx  is not None:
                cv2.line(bd2, (teal_cx,  0), (teal_cx,  bd2.shape[0]), (0, 255, 0), 2)
            if white_cx is not None:
                cv2.line(bd2, (white_cx, 0), (white_cx, bd2.shape[0]), (0, 0, 255), 2)
            cv2.imwrite(os.path.join(TMP, "nte_bar.png"), bd2)

            print(f"\r  [{i:04d}] diff={score} bite={bite} teal={teal_cx} yellow={white_cx}   ",
                  end="", flush=True)
            i += 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print(f"\n\nDone. Check {TMP}")


# ─────────────────────────────────────────────
#  UI  —  Dear PyGui
# ─────────────────────────────────────────────

_CANVAS_W = 520
_CANVAS_H = 38


def _fmt_time(seconds: float) -> str:
    n = int(seconds)
    return f"{n // 3600:02d}:{(n % 3600) // 60:02d}:{n % 60:02d}"


def _draw_bar():
    dpg.delete_item("bar_canvas", children_only=True)
    W, H  = _CANVAS_W, _CANVAS_H
    bar_w = BAR["width"]

    dpg.draw_rectangle([0, H // 4], [W, H * 3 // 4],
                       color=(70, 70, 70, 255), fill=(40, 40, 40, 255),
                       parent="bar_canvas")

    tc = _state["teal_cx"]
    if tc is not None:
        tx = int(tc / bar_w * W)
        hw = int(55 / bar_w * W)
        dpg.draw_rectangle(
            [max(0, tx - hw), H // 4 + 2],
            [min(W, tx + hw), H * 3 // 4 - 2],
            color=(0, 210, 180, 255), fill=(0, 150, 130, 200),
            parent="bar_canvas",
        )

    wc = _state["white_cx"]
    if wc is not None:
        cx = int(wc / bar_w * W)
        dpg.draw_line([cx, 2], [cx, H - 2],
                      color=(255, 220, 0, 255), thickness=3,
                      parent="bar_canvas")


_prev_running = None


def _toggle_debug():
    _state["dbg_mode"] = not _state["dbg_mode"]
    dpg.configure_item("btn_dbg_label",
                       label="Verbose log: ON " if _state["dbg_mode"] else "Verbose log: OFF")
    _log_msg(f"[dbg] verbose logging {'ON — every frame logged' if _state['dbg_mode'] else 'OFF'}")


def _save_frame_now():
    """Manually save the current bar crop with HSV overlays."""
    try:
        bar_crop   = capture_region(BAR)
        hsv        = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)
        teal_mask  = cv2.inRange(hsv, TEAL_LOWER,  TEAL_UPPER)
        white_mask = cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER)
        disp = cv2.resize(bar_crop, (BAR["width"], BAR["height"] * 6))
        tm   = cv2.resize(teal_mask,  (BAR["width"], BAR["height"] * 6))
        wm   = cv2.resize(white_mask, (BAR["width"], BAR["height"] * 6))
        disp[tm > 0] = (0, 220, 150)
        disp[wm > 0] = (0, 200, 255)
        path = os.path.join(TMP, f"nte_dbg_manual_{_state['dbg_frame']:05d}.png")
        cv2.imwrite(path, disp)
        _log_msg(f"[dbg] saved {os.path.basename(path)}  (green=teal mask  cyan=yellow mask)")
    except Exception as e:
        _log_msg(f"[dbg] save failed: {e}")


def _update_ui():
    global _prev_running
    running = _state["running"]

    if running != _prev_running:
        _prev_running = running
        dpg.configure_item("btn_start", enabled=not running)
        dpg.configure_item("btn_stop",  enabled=running)
        dpg.configure_item("lbl_dot",
                           color=(80, 255, 80, 255) if running else (160, 160, 160, 255))

    dpg.set_value("lbl_status", _state["status"])
    dpg.set_value("lbl_fish",   f"Fish: {_state['fish_count']}")
    dpg.set_value("lbl_diff",   f"Diff: {_state['diff_score']}")

    if _state["session_start"] and running:
        dpg.set_value("lbl_time", _fmt_time(time.time() - _state["session_start"]))
    elif not running:
        dpg.set_value("lbl_time", "00:00:00")

    _draw_bar()

    # debug stats (always update so you can inspect even without verbose log)
    tc = _state["teal_cx"]
    wc = _state["white_cx"]
    teal_col   = (0, 210, 180, 255) if tc  is not None else (180, 60, 60, 255)
    yellow_col = (255, 220, 0, 255) if wc  is not None else (180, 60, 60, 255)
    dpg.configure_item("dbg_teal_lbl",   color=teal_col)
    dpg.configure_item("dbg_yellow_lbl", color=yellow_col)
    dpg.set_value("dbg_teal_lbl",
                  f"teal  px={_state['dbg_teal_px']:4d}  area={_state['dbg_teal_area']:5.0f}  "
                  f"cx={str(tc):>5}")
    dpg.set_value("dbg_yellow_lbl",
                  f"yell  px={_state['dbg_yellow_px']:4d}  area={_state['dbg_yellow_area']:5.0f}  "
                  f"cx={str(wc):>5}")
    dpg.set_value("dbg_meta_lbl",
                  f"frame={_state['dbg_frame']:6d}   drops={_state['dbg_drops']}")

    dpg.set_value("log_box", "\n".join(_log))
    dpg.set_y_scroll("log_win", -1.0)


def _apply_settings_cb():
    global STARTUP_DELAY, CAST_WAIT, BITE_TIMEOUT, DEAD_ZONE_PX
    STARTUP_DELAY = dpg.get_value("set_startup")
    CAST_WAIT     = dpg.get_value("set_cast_wait")
    BITE_TIMEOUT  = dpg.get_value("set_bite_timeout")
    DEAD_ZONE_PX  = int(dpg.get_value("set_dead_zone"))
    _log_msg(f"[cfg] startup={STARTUP_DELAY}s  cast={CAST_WAIT}s  "
             f"timeout={BITE_TIMEOUT}s  dead={DEAD_ZONE_PX}px")


def run_ui():
    dpg.create_context()

    with dpg.theme() as _theme:
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_WindowBg,      (15, 15, 20,  255))
            dpg.add_theme_color(dpg.mvThemeCol_ChildBg,       (22, 22, 30,  255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg,       (30, 30, 42,  255))
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered,(38, 38, 55,  255))
            dpg.add_theme_color(dpg.mvThemeCol_Button,        (35, 155, 130, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (50, 190, 165, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive,  (20, 115, 95,  255))
            dpg.add_theme_color(dpg.mvThemeCol_Header,        (35, 155, 130, 100))
            dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, (35, 155, 130, 160))
            dpg.add_theme_color(dpg.mvThemeCol_SliderGrab,    (35, 155, 130, 255))
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark,     (35, 155, 130, 255))
            dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (35, 155, 130, 180))
            dpg.add_theme_style(dpg.mvStyleVar_WindowRounding,  8)
            dpg.add_theme_style(dpg.mvStyleVar_FrameRounding,   4)
            dpg.add_theme_style(dpg.mvStyleVar_ChildRounding,   4)
            dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing,     8, 6)
            dpg.add_theme_style(dpg.mvStyleVar_WindowPadding,  12, 12)

    dpg.bind_theme(_theme)

    platform_str = "Windows  1920x1080" if IS_WINDOWS else "Linux  2560x1440"

    with dpg.window(tag="main_win", no_title_bar=True, no_move=True,
                    no_resize=True, no_scrollbar=True):

        # header
        with dpg.group(horizontal=True):
            dpg.add_text("NTE AutoFisher", color=(0, 220, 195, 255))
            dpg.add_text(f"   {platform_str}", color=(70, 70, 95, 255))

        dpg.add_separator()
        dpg.add_spacer(height=2)

        # status row
        with dpg.group(horizontal=True):
            dpg.add_text("●", tag="lbl_dot", color=(160, 160, 160, 255))
            dpg.add_text("Idle", tag="lbl_status")
            dpg.add_text("   ")
            dpg.add_text("Fish: 0",  tag="lbl_fish")
            dpg.add_text("   ")
            dpg.add_text("00:00:00", tag="lbl_time", color=(110, 110, 135, 255))
            dpg.add_text("   ")
            dpg.add_text("Diff: 0",  tag="lbl_diff", color=(70, 70, 95, 255))

        dpg.add_spacer(height=6)

        # bar visualisation
        dpg.add_text("Bar tracker", color=(70, 70, 100, 255))
        dpg.add_drawlist(tag="bar_canvas", width=_CANVAS_W, height=_CANVAS_H)

        dpg.add_spacer(height=8)

        # control buttons
        with dpg.group(horizontal=True):
            dpg.add_button(label="  START  ", tag="btn_start",
                           callback=lambda: _start_bot(), width=110)
            dpg.add_spacer(width=6)
            dpg.add_button(label="  STOP   ", tag="btn_stop",
                           callback=lambda: _stop_bot(),  width=110, enabled=False)

        dpg.add_spacer(height=8)
        dpg.add_separator()
        dpg.add_spacer(height=4)

        # settings
        with dpg.collapsing_header(label="Settings"):
            with dpg.table(header_row=False, borders_innerV=False,
                           policy=dpg.mvTable_SizingFixedFit):
                dpg.add_table_column(width_fixed=True, init_width_or_weight=160)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=90)

                rows = [
                    ("Startup delay (s)",  "set_startup",      STARTUP_DELAY,  1.0, 30.0, False),
                    ("Cast wait (s)",      "set_cast_wait",    CAST_WAIT,      0.5, 10.0, False),
                    ("Bite timeout (s)",   "set_bite_timeout", BITE_TIMEOUT,  10.0,120.0, False),
                    ("Dead zone (px)",     "set_dead_zone",    DEAD_ZONE_PX,   0,   100,  True),
                ]
                for label, tag, val, lo, hi, is_int in rows:
                    with dpg.table_row():
                        dpg.add_text(label)
                        if is_int:
                            dpg.add_input_int(tag=tag, default_value=int(val), width=88,
                                              min_value=int(lo), max_value=int(hi),
                                              min_clamped=True, max_clamped=True)
                        else:
                            dpg.add_input_float(tag=tag, default_value=float(val),
                                                format="%.1f", width=88,
                                                min_value=lo, max_value=hi,
                                                min_clamped=True, max_clamped=True, step=0.0)

            dpg.add_spacer(height=4)
            dpg.add_button(label="Apply", callback=_apply_settings_cb, width=70)

        dpg.add_spacer(height=4)

        # debug panel
        with dpg.collapsing_header(label="Debug"):
            # live per-frame detection stats — always visible, color-coded
            dpg.add_text("teal  px=   0  area=    0  cx= None",
                         tag="dbg_teal_lbl",   color=(180, 60, 60, 255))
            dpg.add_text("yell  px=   0  area=    0  cx= None",
                         tag="dbg_yellow_lbl", color=(180, 60, 60, 255))
            dpg.add_text("frame=     0   drops=0",
                         tag="dbg_meta_lbl",   color=(100, 100, 120, 255))
            dpg.add_spacer(height=4)
            with dpg.group(horizontal=True):
                # toggle verbose per-frame log
                dpg.add_button(label="Verbose log: OFF", tag="btn_dbg_label",
                               callback=_toggle_debug, width=150)
                dpg.add_spacer(width=6)
                # manually save the current bar crop + HSV masks to %TEMP%
                dpg.add_button(label="Save frame now", callback=_save_frame_now, width=130)
            dpg.add_spacer(height=4)
            dpg.add_text(f"Drop images auto-saved to {TMP}", color=(70, 70, 90, 255))
            dpg.add_text("green overlay = teal mask   cyan overlay = yellow mask",
                         color=(70, 70, 90, 255))

        dpg.add_spacer(height=4)
        dpg.add_separator()
        dpg.add_spacer(height=4)

        # log
        dpg.add_text("Log", color=(70, 70, 100, 255))
        with dpg.child_window(tag="log_win", width=-1, height=165, border=True):
            dpg.add_text("", tag="log_box", wrap=510)

    # admin warning modal (Windows only)
    if IS_WINDOWS:
        try:
            if not ctypes.windll.shell32.IsUserAnAdmin():
                with dpg.window(label="Administrator required", modal=True,
                                tag="admin_modal", show=True,
                                width=360, height=132, pos=[90, 135],
                                no_resize=True):
                    dpg.add_text("Not running as Administrator!",
                                 color=(255, 90, 90, 255))
                    dpg.add_text("Steam games block input from lower-integrity")
                    dpg.add_text("processes — keys will not reach the game.")
                    dpg.add_spacer(height=8)
                    dpg.add_button(
                        label="OK", width=60,
                        callback=lambda: dpg.configure_item("admin_modal", show=False),
                    )
        except Exception:
            pass

    dpg.create_viewport(title="NTE AutoFisher", width=574, height=660)
    dpg.setup_dearpygui()
    dpg.show_viewport()
    dpg.set_primary_window("main_win", True)

    while dpg.is_dearpygui_running():
        _update_ui()
        dpg.render_dearpygui_frame()

    dpg.destroy_context()


# ─────────────────────────────────────────────
#  HEADLESS  (--no-ui)
# ─────────────────────────────────────────────

def run_headless():
    def handle_stop(sig, frame):
        print("\n[!] Stopping...")
        _state["running"] = False
        release_all_keys()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_stop)
    try:
        signal.signal(signal.SIGTERM, handle_stop)
    except (OSError, ValueError):
        pass

    _start_bot()
    while _state["running"] or (_bot_thread and _bot_thread.is_alive()):
        time.sleep(0.5)


# ─────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────

def main():
    if "--calibrate" in sys.argv:
        calibration_mode()
        return
    if "--no-ui" in sys.argv:
        print("NTE AutoFisher — headless")
        run_headless()
        return
    run_ui()


if __name__ == "__main__":
    main()
