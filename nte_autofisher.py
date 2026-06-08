"""
NTE (Neverness to Everness) - Auto Fisher
==========================================
Platform: Arch Linux, Hyprland (Wayland), Steam + DW-Proton
Capture:  grim (Wayland screenshotter)
Input:    ydotool (Wayland key injection, requires ydotoold running)

Requirements:
    pip install opencv-python numpy
    System: grim, ydotool (both already confirmed working)

Run (no sudo needed):
    /path/to/venv/bin/python nte_autofisher.py

Controls (in the terminal running this script):
    Ctrl+C = stop cleanly

The bot starts automatically. Switch to the game within STARTUP_DELAY seconds.

Calibration:
    python nte_autofisher.py --calibrate
    Saves debug PNGs to /tmp/ so you can inspect what the bot sees.
"""

import sys
import time
import subprocess
import threading
import signal
import cv2
import numpy as np

# ─────────────────────────────────────────────
#  DISPLAY
#  Capturing only DP-1 (main monitor, 2560x1440, scale 1.0)
#  so grim output is exactly 2560x1440 — no scaling needed.
# ─────────────────────────────────────────────

GRIM_OUTPUT = "DP-1"  # hyprctl monitor name for the main display
SCALE = 1.0

def _get_monitor_offset(name):
    """Return (x, y) compositor offset for the named monitor via hyprctl."""
    import json
    result = subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True)
    for m in json.loads(result.stdout):
        if m["name"] == name:
            return m["x"], m["y"]
    return 0, 0

_MON_X, _MON_Y = _get_monitor_offset(GRIM_OUTPUT)


def s(x):
    """Scale a logical-pixel coordinate to grim-capture space."""
    return int(x * SCALE)


# ─────────────────────────────────────────────
#  REGIONS (in logical 2560x1440 pixels)
#  These are cropped from the full grim screenshot.
#
#  HOOK_ICON: bottom-right hook icon — watched for the blue glowing ring
#             that appears when a fish bites (no ring = no bite)
#  BAR:       top-center fishing bar, full width, watched during tracking
# ─────────────────────────────────────────────

# In logical coords (will be scaled on use)
HOOK_ICON_REGION = {"top": 850, "left": 1650, "width": 150, "height": 130}  # unused for detection, kept for calibration
BITE_BANNER_REGION = {"top": 155, "left": 380, "width": 1050, "height": 175}  # dark pill banner at top-center on bite
BAR              = {"top": 40,  "left": 700,  "width": 1150, "height": 107}


def crop_region(img, region):
    """Crop a region dict from a full grim screenshot (already scaled)."""
    t = s(region["top"])
    l = s(region["left"])
    b = t + s(region["height"])
    r = l + s(region["width"])
    return img[t:b, l:r]


# ─────────────────────────────────────────────
#  HSV COLOR RANGES
# ─────────────────────────────────────────────

# "Fish on the hook!" banner: a dark near-black pill that appears at top-center on bite.
# Sky/ocean above is always bright (V>100); the banner background is very dark (V<80).
BANNER_DARK_LOWER     = np.array([0,   0,   0])
BANNER_DARK_UPPER     = np.array([180, 255, 80])
BANNER_DARK_THRESHOLD = 15000  # unused, kept for reference
BANNER_DIFF_THRESHOLD = 2000000  # sum of frame diff = bite

# Kept for calibration reference only
BITE_BLUE_LOWER    = np.array([85,  150, 180])
BITE_BLUE_UPPER    = np.array([115, 255, 255])
BITE_BLUE_THRESHOLD = 25

# Safe zone (moving target) in fishing bar — highly saturated cyan-green
TEAL_LOWER = np.array([75,  190, 190])
TEAL_UPPER = np.array([100, 255, 255])

# Cursor (player position) — bright yellow
WHITE_LOWER = np.array([18,  115, 240])
WHITE_UPPER = np.array([40,  150, 255])

MIN_TEAL_AREA  = 30
MIN_WHITE_AREA = 8

# ─────────────────────────────────────────────
#  TIMING
# ─────────────────────────────────────────────

STARTUP_DELAY    = 5.0   # s — time to switch to game after starting
BITE_POLL_DELAY  = 0.08  # s — how often to check for bite
BITE_TIMEOUT     = 40.0  # s — give up and recast if no bite
CAST_WAIT        = 2.5   # s — wait after pressing F before watching for bite (cast animation takes ~2s)
HOOK_DELAY       = 0.5   # s — wait after pressing F to hook (bar needs time to appear)
DEAD_ZONE_PX     = 20    # logical px — dead zone at center of bar
LOOP_DELAY       = 0.04  # s — bar tracking loop (~25 fps, grim is slower than mss)
BAR_GONE_CONFIRM = 25    # consecutive frames with no bar = done (~1s at 25fps)
CATCH_ANIM_WAIT  = 2.0   # s — catch animation before ESC
POST_ESC_WAIT    = 1.0   # s — wait after ESC before next cast

# ─────────────────────────────────────────────
#  SCREEN CAPTURE via grim
# ─────────────────────────────────────────────

def capture_screen():
    """Full-screen capture — only used by calibration mode."""
    result = subprocess.run(
        ["grim", "-o", GRIM_OUTPUT, "-t", "png", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    arr = np.frombuffer(result.stdout, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def capture_region(region):
    """
    Capture only the specified region. Much faster than full-screen:
    640x85 BAR region encodes ~10x faster than 2560x1440.
    Returns BGR image already cropped to the region (no further cropping needed).
    """
    l = s(region["left"])
    t = s(region["top"])
    w = s(region["width"])
    h = s(region["height"])
    result = subprocess.run(
        ["grim", "-g", f"{_MON_X + l},{_MON_Y + t} {w}x{h}", "-t", "png", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    arr = np.frombuffer(result.stdout, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


# ─────────────────────────────────────────────
#  KEY INPUT via ydotool
#  ydotool key codes: f=33, Escape=9, a=38, d=40
#  Format for key: "CODE:1" = press, "CODE:0" = release
# ─────────────────────────────────────────────

KEY_F   = "33"
KEY_ESC = "1"
KEY_A   = "30"
KEY_D   = "32"

def ydotool_press(keycode):
    """Press and release a key."""
    subprocess.run(
        ["ydotool", "key", "--key-delay", "50",
         f"{keycode}:1", f"{keycode}:0"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

def ydotool_down(keycode):
    """Hold a key down."""
    subprocess.run(
        ["ydotool", "key", "--key-delay", "0", f"{keycode}:1"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

def ydotool_up(keycode):
    """Release a key."""
    subprocess.run(
        ["ydotool", "key", "--key-delay", "0", f"{keycode}:0"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

# ─────────────────────────────────────────────
#  STATE
# ─────────────────────────────────────────────

running  = False
key_held = None  # 'a', 'd', or None

def hold(direction):
    global key_held
    if key_held == direction:
        return
    release_keys()
    if direction == 'a':
        ydotool_down(KEY_A)
    else:
        ydotool_down(KEY_D)
    key_held = direction

def release_keys():
    global key_held
    if key_held == 'a':
        ydotool_up(KEY_A)
    elif key_held == 'd':
        ydotool_up(KEY_D)
    key_held = None

def release_all_keys():
    release_keys()

# ─────────────────────────────────────────────
#  DETECTION
# ─────────────────────────────────────────────

def detect_bite(banner_crop, prev_frame):
    """Bite = large sudden change between consecutive frames (banner pop-in)."""
    diff = cv2.absdiff(banner_crop, prev_frame)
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
    M = cv2.moments(best)
    if M["m00"] == 0:
        return None, 0
    return int(M["m10"] / M["m00"]), area


def detect_bar(bar_crop, last_white_x=None):
    hsv = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)

    teal_mask  = cv2.inRange(hsv, TEAL_LOWER,  TEAL_UPPER)
    white_mask = cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER)

    teal_cx,  teal_area  = find_cx(teal_mask)
    white_cx, white_area = find_cx(white_mask, last_x=last_white_x, morph=False)
    print(f"\r  [raw] teal_px={cv2.countNonZero(teal_mask)} teal_area={teal_area:.0f} yellow_px={cv2.countNonZero(white_mask)} yellow_area={white_area:.0f}    ", end="", flush=True)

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
    ydotool_press(KEY_F)
    time.sleep(CAST_WAIT)

    deadline = time.time() + BITE_TIMEOUT
    print("[2/4] Waiting for bite...")

    prev_frame = capture_region(BITE_BANNER_REGION)

    bite_streak = 0
    last_score = 0
    while running and time.time() < deadline:
        banner_crop = capture_region(BITE_BANNER_REGION)
        bite, score = detect_bite(banner_crop, prev_frame)
        prev_frame = banner_crop
        print(f"  diff: {score}", end="\r")

        if bite:
            bite_streak += 1
            last_score = score
        else:
            bite_streak = 0

        if bite_streak >= 2:
            print(f"[3/4] Bite! (diff: {last_score}) — hooking fish...")
            ydotool_press(KEY_F)
            time.sleep(HOOK_DELAY)
            return True

        time.sleep(BITE_POLL_DELAY)

    if running:
        print("[!] No bite — recasting.")
    return False


def phase_track():
    print("[4/4] Tracking bar...")
    no_bar_frames = 0
    last_white_x = None
    saved = False

    while running:
        bar_crop = capture_region(BAR)
        if not saved:
            cv2.imwrite("/tmp/bar_live.png", bar_crop)
            hsv = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)
            t = cv2.countNonZero(cv2.inRange(hsv, TEAL_LOWER, TEAL_UPPER))
            y = cv2.countNonZero(cv2.inRange(hsv, WHITE_LOWER, WHITE_UPPER))
            print(f"  [dbg] teal={t} yellow={y} saved /tmp/bar_live.png")
            saved = True
        teal_cx, white_cx = detect_bar(bar_crop, last_white_x)
        if white_cx is not None:
            last_white_x = white_cx

        if teal_cx is None:
            no_bar_frames += 1
            print(f"\r  no bar ({no_bar_frames}/{BAR_GONE_CONFIRM}) teal=None yellow={white_cx}    ", end="", flush=True)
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

        diff = teal_cx - white_cx
        action = "HOLD" if abs(diff) <= DEAD_ZONE_PX else ("D>" if diff > 0 else "<A")
        print(f"\r  teal={teal_cx:4d} yellow={white_cx:4d} diff={diff:+4d} [{action}]    ", end="", flush=True)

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
        ydotool_press(KEY_ESC)
        time.sleep(POST_ESC_WAIT)

# ─────────────────────────────────────────────
#  CALIBRATION MODE
# ─────────────────────────────────────────────

def calibration_mode():
    print("\n=== CALIBRATION MODE ===")
    print("Capturing screen and saving debug images to /tmp/")
    print("Open /tmp/nte_banner.png and /tmp/nte_bar.png to inspect.\n")
    print("Press Ctrl+C to stop continuous capture.\n")

    i = 0
    try:
        while True:
            img = capture_screen()
            if i == 0:
                print(f"  grim capture size: {img.shape[1]}x{img.shape[0]}")

            banner_crop = crop_region(img, BITE_BANNER_REGION)
            bar_crop    = crop_region(img, BAR)

            bite, dark_px = detect_bite(banner_crop)
            teal_cx, white_cx = detect_bar(bar_crop)

            # Annotate banner region
            banner_disp = cv2.resize(banner_crop, (BITE_BANNER_REGION["width"], BITE_BANNER_REGION["height"] * 2))
            status = "BITE!" if bite else "waiting"
            color  = (0, 255, 255) if bite else (100, 100, 100)
            cv2.putText(banner_disp, f"{status} ({dark_px} dark px)", (5, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
            cv2.imwrite("/tmp/nte_banner.png", banner_disp)

            # Annotate bar image
            bar_disp = cv2.resize(bar_crop, (BAR["width"], BAR["height"] * 8))
            if teal_cx is not None:
                cv2.line(bar_disp, (teal_cx, 0),
                         (teal_cx, bar_disp.shape[0]), (0, 255, 0), 2)
            if white_cx is not None:
                cv2.line(bar_disp, (white_cx, 0),
                         (white_cx, bar_disp.shape[0]), (0, 0, 255), 2)
            cv2.putText(bar_disp, f"Teal={teal_cx} Yellow={white_cx}", (10, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 255), 2)
            cv2.imwrite("/tmp/nte_bar.png", bar_disp)

            print(f"\r  [{i:04d}] Banner: {dark_px} dark px bite={bite} | "
                  f"Bar: teal={teal_cx} yellow={white_cx}   ",
                  end="", flush=True)
            i += 1
            time.sleep(0.5)

    except KeyboardInterrupt:
        print("\n\nDone. Check /tmp/nte_banner.png and /tmp/nte_bar.png")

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


def main():
    global running

    if "--calibrate" in sys.argv:
        calibration_mode()
        return

    print("=========================================")
    print("  NTE Auto Fisher")
    print("  Arch + Hyprland + Proton")
    print("=========================================")
    print(f"  Starting in {int(STARTUP_DELAY)}s — switch to game now!")
    print("  Ctrl+C to stop")
    print("=========================================\n")

    def handle_stop(sig, frame):
        global running
        print("\n[!] Stopping...")
        running = False
        release_all_keys()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    time.sleep(STARTUP_DELAY)

    bot_loop()


if __name__ == "__main__":
    main()
